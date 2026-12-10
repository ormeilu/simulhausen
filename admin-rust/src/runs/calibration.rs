use std::collections::HashMap;

use laravel::db::{self, Builder, col};
use laravel::http::{Streamed, header};
use laravel::inertia::{self, Page};
use laravel::prelude::*;
use laravel::str::Uuid;
use serde::Serialize;
use serde_json::{Value, json};
use url::form_urlencoded;

use super::data::{self, Scope, invalid, valid_alias};
use super::views::is_terminal;
use crate::evidence;

const PAGE_SIZE: u64 = 50;

pub(super) async fn index(request: Request) -> laravel::Result<Page> {
    let scope = Scope::require(&request, "reader").await?;
    let params: HashMap<_, _> = form_urlencoded::parse(request.uri().query().unwrap_or_default().as_bytes()).collect();
    let sort = params
        .get("sort")
        .zip(params.get("direction"))
        .and_then(|(key, direction)| {
            let column = match key.as_ref() {
                "scenario" => "j.scenario_id",
                "criterion" => "r.criterion",
                "human" => "r.verdict",
                "review" => "r.reason",
                _ => return None,
            };
            let order = match direction.as_ref() {
                "asc" => col(column).asc(),
                "desc" => col(column).desc(),
                _ => return None,
            };
            Some((order, json!({"key": key, "direction": direction})))
        });
    let current = params
        .get("page")
        .and_then(|p| p.parse::<u64>().ok())
        .filter(|p| *p > 0)
        .unwrap_or(1);
    let mut query = reviews(scope.id());
    let total = query.count().await?;
    let mut sort_prop = Value::Null;
    if let Some((order, prop)) = sort {
        sort_prop = prop;
        query = query.order_by(order);
    }
    let offset = current.saturating_sub(1).saturating_mul(PAGE_SIZE);
    let rows = if offset < total {
        query
            .latest("r.created_at")
            .order_by("r.id")
            .limit(PAGE_SIZE)
            .offset(offset)
            .get::<Review>()
            .await?
    } else {
        Vec::new()
    };
    let paginator = pagination(&request, current, total, &rows);
    Ok(page(&scope)
        .await?
        .with("reviews", paginator)
        .with("reviewSort", sort_prop))
}

pub(super) async fn export(request: Request) -> laravel::Result<Streamed> {
    let scope = Scope::require(&request, "reader").await?;
    let stream = Streamed::channel(move |sender| async move {
        let mut last = None;
        loop {
            let mut query = reviews(scope.id()).order_by("r.id").limit(100);
            if let Some(id) = last {
                query = query.filter(col("r.id").gt(id));
            }
            let batch = query.get::<Review>().await?;
            if batch.is_empty() {
                return Ok(());
            }
            for review in batch {
                last = Some(review.id);
                let evidence = review.export_evidence(&scope).await?;
                let mut line =
                    json!({"format":"simulhausen-review/1", "review": review, "evidence": evidence}).to_string();
                line.push('\n');
                sender.send(line).await?;
            }
        }
    });
    Ok(stream
        .content_type("application/x-ndjson")
        .with_header(
            header::CONTENT_DISPOSITION,
            "attachment; filename=\"judge-reviews.jsonl\"",
        )
        .with_header(header::CACHE_CONTROL, "private, no-store"))
}

pub(super) async fn compare(request: Request) -> laravel::Result<Page> {
    let scope = Scope::require(&request, "reader").await?;
    let candidate_id = data::required_query_uuid(&request, "candidate")?;
    let candidate = data::job(scope.id(), candidate_id, None).await?;
    if candidate["operation"] != "regrade" || !is_terminal(&candidate) {
        return Err(laravel::abort_with(422, "Select a regrade of saved evidence."));
    }
    let source_id = candidate["payload"]["source_job_id"]
        .as_str()
        .ok_or_else(|| laravel::abort_with(422, "No source attempt recorded."))?;
    let source_id = Uuid::try_parse(source_id).map_err(|_| laravel::abort(404))?;
    let source = data::job(scope.id(), source_id, None).await?;
    let reports = Reports::load(&source_id.to_string(), Some(&candidate_id.to_string())).await?;
    let rows = reviews(scope.id())
        .filter(col("r.job_id").eq(source_id))
        .oldest("r.created_at")
        .order_by("r.id")
        .get::<Review>()
        .await?
        .iter()
        .map(|review| review.verdicts(&reports))
        .collect::<Vec<_>>();
    Ok(page(&scope).await?.with(
        "comparison",
        json!({
            "source_id": source_id, "candidate_id": candidate_id, "source_run": source["run_id"],
            "candidate_run": candidate["run_id"], "rows": rows,
        }),
    ))
}

pub(super) async fn dataset(request: Request) -> laravel::Result<Page> {
    let scope = Scope::require(&request, "reader").await?;
    let environment = data::required_query_uuid(&request, "environment")?;
    let judge = data::query_field(&request, "judge")
        .filter(|alias| valid_alias(alias))
        .ok_or_else(|| invalid("judge", "Choose a valid judge alias."))?;
    let candidates = dataset_candidates(scope.id()).await?;
    let environment_id = environment.to_string();
    let selected = candidates
        .iter()
        .find(|candidate| candidate["environment_id"] == environment_id && candidate["judge"] == judge)
        .or_abort(404)?;
    let regrades = dataset_regrades(scope.id(), environment, &judge).await?;
    let mut groups: Vec<(Uuid, Vec<Review>)> = Vec::new();
    let mut positions = HashMap::new();
    for review in reviews(scope.id())
        .filter(col("j.operation").is_in(["execute", "repeat"]))
        .latest("r.created_at")
        .order_by("r.id")
        .get::<Review>()
        .await?
    {
        let index = *positions.entry(review.job_id).or_insert_with(|| {
            let index = groups.len();
            groups.push((review.job_id, Vec::new()));
            index
        });
        groups[index].1.push(review);
    }
    let mut rows = Vec::new();
    let mut regraded_recordings = 0;
    let mut paired = 0;
    let mut original_matches = 0;
    let mut candidate_matches = 0;
    for (job, reviews) in &groups {
        let source = job.to_string();
        let candidate = regrades.get(&source);
        regraded_recordings += usize::from(candidate.is_some());
        let candidate_id = candidate.map(|(id, _)| id.to_string());
        let reports = Reports::load(&source, candidate_id.as_deref()).await?;
        for review in reviews {
            let mut row = review.verdicts(&reports);
            row["source_id"] = json!(job);
            row["source_run"] = json!(review.run_id);
            row["candidate_id"] = json!(candidate.map(|(id, _)| id));
            row["candidate_run"] = json!(candidate.map(|(_, run)| run));
            row["scenario"] = json!(review.scenario_id);
            if !row["original"].is_null() && !row["candidate"].is_null() {
                paired += 1;
                original_matches += usize::from(row["original"] == row["human"]);
                candidate_matches += usize::from(row["candidate"] == row["human"]);
            }
            rows.push(row);
        }
    }
    Ok(inertia::render(
        "Projects/Calibration",
        json!({
            "project": scope.project(), "sources": sources(scope.id()).await?, "datasetCandidates": candidates,
            "dataset": {
                "selection": selected, "rows": rows, "recordings": groups.len(), "regraded_recordings": regraded_recordings,
                "paired": paired, "original_matches": original_matches, "candidate_matches": candidate_matches,
            },
        }),
    ))
}

async fn page(scope: &Scope) -> laravel::Result<Page> {
    Ok(inertia::render(
        "Projects/Calibration",
        json!({
            "project": scope.project(), "sources": sources(scope.id()).await?, "datasetCandidates": dataset_candidates(scope.id()).await?,
        }),
    ))
}

#[derive(db::FromRow, Serialize)]
struct Review {
    id: Uuid,
    job_id: Uuid,
    user_id: i64,
    criterion: String,
    verdict: String,
    reason: String,
    expected_answer: Option<String>,
    created_at: Option<String>,
    run_id: Uuid,
    scenario_id: String,
    reviewer: Option<String>,
}

impl Review {
    fn verdicts(&self, reports: &Reports) -> Value {
        json!({
            "id": self.id, "reviewer": self.reviewer, "reviewed_at": self.created_at, "criterion": self.criterion,
            "human": self.verdict, "reason": self.reason, "expected_answer": self.expected_answer,
            "original": evidence::verdict(reports.original.as_ref(), &self.criterion),
            "candidate": evidence::verdict(reports.candidate.as_ref(), &self.criterion),
        })
    }

    async fn export_evidence(&self, scope: &Scope) -> laravel::Result<Vec<Value>> {
        let job = self.job_id;
        let run_url = scope.run_url(self.run_id);
        db::query!("SELECT id, name, sha256 FROM job_artifacts WHERE job_id = {job} ORDER BY name")
            .select()
            .await?
            .into_iter()
            .map(|row| {
                Ok(json!({
                    "name": row.try_get::<String>("name")?, "sha256": row.try_get::<String>("sha256")?,
                    "href": format!("{run_url}/artifacts/{}", row.try_get::<Uuid>("id")?),
                }))
            })
            .collect()
    }
}

struct Reports {
    original: Option<Value>,
    candidate: Option<Value>,
}

impl Reports {
    async fn load(source: &str, candidate: Option<&str>) -> laravel::Result<Self> {
        let original = evidence::json(source, "result.json").await?;
        let candidate = match candidate {
            Some(candidate) => evidence::json(candidate, "result.json").await?,
            None => None,
        };
        Ok(Self { original, candidate })
    }
}

fn reviews(project: Uuid) -> Builder {
    db::table("reviews as r")
        .join("jobs as j", col("j.id").eq(col("r.job_id")))
        .left_join("users as u", col("u.id").eq(col("r.user_id")))
        .filter(col("j.project_id").eq(project))
        .select([
            "r.id",
            "r.job_id",
            "r.user_id",
            "r.criterion",
            "r.verdict",
            "r.reason",
            "r.expected_answer",
            "j.run_id",
            "j.scenario_id",
            "u.name as reviewer",
        ])
        .add_select((db::raw!("CAST(r.created_at AS TEXT)").alias("created_at"),))
}

async fn sources(project: Uuid) -> laravel::Result<Vec<Value>> {
    let rows = db::query!(
        "SELECT j.id, j.status, CAST(j.created_at AS TEXT) AS created_at,
                j.payload ->> 'source_job_id' AS source, (j.payload -> 'inputs') ->> 'judge_alias' AS judge
         FROM jobs j WHERE j.project_id = {project} AND j.operation = 'regrade' AND j.status IN ('pass', 'fail', 'unverified')
         ORDER BY j.created_at DESC, j.id DESC"
    ).select().await?;
    let mut regrades: HashMap<String, Vec<Value>> = HashMap::new();
    for row in rows {
        if let Some(source) = row.try_get::<Option<String>>("source")? {
            let child = json!({
                "id": row.try_get::<Uuid>("id")?, "status": row.try_get::<String>("status")?,
                "created_at": row.try_get::<Option<String>>("created_at")?, "source": source,
                "judge": row.try_get::<Option<String>>("judge")?,
            });
            regrades.entry(source).or_default().push(child);
        }
    }
    db::query!(
        "SELECT j.id, j.scenario_id, j.run_id, CAST(j.created_at AS TEXT) AS created_at,
                j.payload ->> 'name' AS name, (j.payload -> 'inputs') ->> 'judge_alias' AS judge,
                (SELECT COUNT(*) FROM reviews r WHERE r.job_id = j.id) AS review_count
         FROM jobs j WHERE j.project_id = {project} AND EXISTS (
            SELECT 1 FROM jobs child WHERE child.project_id = j.project_id AND child.operation = 'regrade'
              AND child.status IN ('pass', 'fail', 'unverified') AND child.payload ->> 'source_job_id' = CAST(j.id AS TEXT)
         ) ORDER BY review_count DESC, j.created_at DESC, j.id DESC"
    ).select().await?.into_iter().map(|row| {
        let id: Uuid = row.try_get("id")?;
        Ok(json!({
            "id": id, "scenario_id": row.try_get::<String>("scenario_id")?, "run_id": row.try_get::<Uuid>("run_id")?,
            "created_at": row.try_get::<Option<String>>("created_at")?, "name": row.try_get::<Option<String>>("name")?,
            "judge": row.try_get::<Option<String>>("judge")?, "review_count": row.try_get::<i64>("review_count")?,
            "regrades": regrades.remove(&id.to_string()).unwrap_or_default(),
        }))
    }).collect()
}

async fn dataset_candidates(project: Uuid) -> laravel::Result<Vec<Value>> {
    db::query!(
        "SELECT DISTINCT j.environment_id, e.name AS environment, (j.payload -> 'inputs') ->> 'judge_alias' AS judge
         FROM jobs j JOIN environments e ON e.id = j.environment_id AND e.project_id = j.project_id
         JOIN jobs source ON source.project_id = j.project_id AND CAST(source.id AS TEXT) = j.payload ->> 'source_job_id'
         WHERE j.project_id = {project} AND j.operation = 'regrade' AND j.status IN ('pass', 'fail', 'unverified')
           AND (j.payload -> 'inputs') ->> 'judge_alias' IS NOT NULL AND source.operation IN ('execute', 'repeat')
           AND EXISTS (SELECT 1 FROM reviews r WHERE r.job_id = source.id)
         ORDER BY environment, judge"
    ).select().await?.into_iter().map(|row| Ok(json!({
        "environment_id": row.try_get::<Uuid>("environment_id")?, "environment": row.try_get::<String>("environment")?,
        "judge": row.try_get::<String>("judge")?,
    }))).collect()
}

async fn dataset_regrades(
    project: Uuid,
    environment: Uuid,
    judge: &str,
) -> laravel::Result<HashMap<String, (Uuid, Uuid)>> {
    let mut regrades = HashMap::new();
    let rows = db::query!(
        "SELECT j.id, j.run_id, j.payload ->> 'source_job_id' AS source_id
         FROM jobs j JOIN jobs source ON source.project_id = j.project_id AND CAST(source.id AS TEXT) = j.payload ->> 'source_job_id'
         WHERE j.project_id = {project} AND j.environment_id = {environment} AND j.operation = 'regrade'
           AND j.status IN ('pass', 'fail', 'unverified') AND (j.payload -> 'inputs') ->> 'judge_alias' = {judge}
           AND source.operation IN ('execute', 'repeat') AND EXISTS (SELECT 1 FROM reviews r WHERE r.job_id = source.id)
         ORDER BY j.created_at DESC, j.id DESC"
    ).select().await?;
    for row in rows {
        let source: String = row.try_get("source_id")?;
        regrades
            .entry(source)
            .or_insert((row.try_get("id")?, row.try_get("run_id")?));
    }
    Ok(regrades)
}

fn pagination(request: &Request, page: u64, total: u64, rows: &[Review]) -> Value {
    let last = total.div_ceil(PAGE_SIZE).max(1);
    let path = laravel::url::to(request.path());
    let query: Vec<_> = form_urlencoded::parse(request.uri().query().unwrap_or_default().as_bytes())
        .filter(|(key, _)| key != "page")
        .collect();
    let href = |page: u64| {
        let query = form_urlencoded::Serializer::new(String::new())
            .extend_pairs(query.iter().map(|(key, value)| (key, value)))
            .append_pair("page", &page.to_string())
            .finish();
        format!("{path}?{query}")
    };
    let previous = (page > 1).then(|| href(page - 1));
    let next = (page < last).then(|| href(page + 1));
    let mut links = vec![json!({"url": previous, "label":"&laquo; Previous", "active":false})];
    let visible = (1..=last.min(2))
        .chain(page.saturating_sub(3).max(1)..=page.saturating_add(3).min(last))
        .chain(last.saturating_sub(1).max(1)..=last)
        .collect::<std::collections::BTreeSet<_>>();
    let mut prior = 0;
    for index in visible {
        if index > prior + 1 {
            links.push(json!({"url": null, "label": "...", "active": false}));
        }
        links.push(json!({"url": href(index), "label": index.to_string(), "active": page == index}));
        prior = index;
    }
    links.push(json!({"url": next, "label":"Next &raquo;", "active":false}));
    let start = page.saturating_sub(1).saturating_mul(PAGE_SIZE);
    json!({
        "data": rows, "current_page": page, "per_page": PAGE_SIZE, "total": total, "path": path, "last_page": last,
        "first_page_url": href(1), "last_page_url": href(last), "prev_page_url": previous, "next_page_url": next, "links": links,
        "from": (!rows.is_empty()).then(|| start + 1), "to": (!rows.is_empty()).then(|| start + rows.len() as u64),
    })
}
