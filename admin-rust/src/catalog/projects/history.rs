use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap};

use laravel::db::{self, FromRow};
use laravel::http::Request;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::suite_policy::{gate, status};

const PAGE_SIZE: i64 = 100;

#[derive(Clone, Copy)]
struct Sort {
    key: SortKey,
    ascending: bool,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum SortKey {
    Name,
    Status,
    Environment,
    Created,
}

impl Sort {
    fn read(query: &HistoryQuery) -> Option<Self> {
        let key = match query.sort.as_deref()? {
            "name" => SortKey::Name,
            "status" => SortKey::Status,
            "environment" => SortKey::Environment,
            "created" => SortKey::Created,
            _ => return None,
        };
        let ascending = match query.direction.as_deref()? {
            "asc" => true,
            "desc" => false,
            _ => return None,
        };
        Some(Self { key, ascending })
    }

    fn direction(self) -> &'static str {
        if self.ascending { "asc" } else { "desc" }
    }

    fn key(self) -> &'static str {
        match self.key {
            SortKey::Name => "name",
            SortKey::Status => "status",
            SortKey::Environment => "environment",
            SortKey::Created => "created",
        }
    }

    fn compare(self, left: &str, right: &str) -> Ordering {
        match left.is_empty().cmp(&right.is_empty()) {
            Ordering::Equal if self.ascending => natural_cmp(left, right),
            Ordering::Equal => natural_cmp(right, left),
            ordering => ordering,
        }
    }
}

#[laravel::query]
struct HistoryQuery {
    sort: Option<String>,
    direction: Option<String>,
    page: Option<i64>,
}

#[derive(FromRow)]
struct Run {
    id: Uuid,
    name: Option<String>,
    environment: Option<String>,
    operation: Option<String>,
    suite_release: Option<String>,
    policy: Option<String>,
    created_at: String,
}

impl Run {
    fn summary(&self, jobs: &[Value]) -> laravel::Result<Value> {
        let manifest = self.gate_manifest()?;
        let gate = gate(&manifest, jobs);
        let outcome = status(gate.as_ref(), jobs);
        Ok(json!({
            "id": self.id, "name": self.name, "triage": triage(outcome, gate.as_ref(), jobs), "status": outcome,
            "created_at": self.created_at, "environment": self.environment, "operation": self.operation,
        }))
    }

    fn gate_manifest(&self) -> laravel::Result<Value> {
        let policy = self.policy.as_deref().map(serde_json::from_str::<Value>).transpose()?;
        Ok(json!({ "suite_release": self.suite_release, "policy": policy }))
    }

    fn sort_value(&self, key: SortKey, names: &HashMap<&str, &str>, jobs: &[Value]) -> laravel::Result<String> {
        Ok(match key {
            SortKey::Name => self
                .name
                .as_deref()
                .filter(|name| !name.is_empty())
                .map(str::to_owned)
                .unwrap_or_else(|| self.id.to_string()[..8].to_owned()),
            SortKey::Status => {
                let manifest = self.gate_manifest()?;
                status(gate(&manifest, jobs).as_ref(), jobs).to_owned()
            }
            SortKey::Environment => {
                let slug = self.environment.as_deref().unwrap_or_default();
                names.get(slug).copied().unwrap_or(slug).to_owned()
            }
            SortKey::Created => self.created_at.clone(),
        })
    }
}

struct Candidate {
    id: Uuid,
    created_at: String,
    value: String,
}

pub(super) async fn page(
    request: &Request,
    project: Uuid,
    environments: &[Value],
) -> laravel::Result<(Vec<Value>, Value, Value)> {
    let query = request.query::<HistoryQuery>().await?;
    let sort = Sort::read(&query);
    let number = query.page.unwrap_or(1).max(1);
    let offset = (number - 1).saturating_mul(PAGE_SIZE);
    let mut runs = match sort {
        Some(sort) if sort.key != SortKey::Created => sorted_page(project, sort, environments, offset).await?,
        _ => recent_page(project, sort.is_some_and(|sort| sort.ascending), offset).await?,
    };
    let more = runs.len() > PAGE_SIZE as usize;
    runs.truncate(PAGE_SIZE as usize);
    let jobs = jobs_for(project, &runs, true).await?;
    let runs = runs
        .iter()
        .map(|run| run.summary(jobs.get(&run.id).map(Vec::as_slice).unwrap_or_default()))
        .collect::<laravel::Result<Vec<_>>>()?;
    let href = |page| {
        let path = request.path();
        match sort {
            Some(sort) => format!("{path}?sort={}&direction={}&page={page}", sort.key(), sort.direction()),
            None => format!("{path}?page={page}"),
        }
    };
    let pages = json!({
        "previous": (number > 1).then(|| href(number - 1)),
        "next": more.then(|| href(number.saturating_add(1))),
    });
    let sort = sort.map(|sort| json!({"key": sort.key(), "direction": sort.direction()}));
    Ok((runs, pages, json!(sort)))
}

async fn recent_page(project: Uuid, ascending: bool, offset: i64) -> laravel::Result<Vec<Run>> {
    let limit = PAGE_SIZE + 1;
    db::query!(
        "SELECT id, CAST(created_at AS TEXT) AS created_at,
        manifest ->> 'name' AS name, manifest ->> 'environment' AS environment, manifest ->> 'operation' AS operation,
        manifest ->> 'suite_release' AS suite_release, CAST(manifest -> 'policy' AS TEXT) AS policy
        FROM runs WHERE project_id = {project}
        ORDER BY CASE WHEN {ascending} THEN runs.created_at END ASC,
                 CASE WHEN NOT {ascending} THEN runs.created_at END DESC, id DESC
        LIMIT {limit} OFFSET {offset}"
    )
    .select_as()
    .await
}

async fn sorted_page(project: Uuid, sort: Sort, environments: &[Value], offset: i64) -> laravel::Result<Vec<Run>> {
    let names = environments
        .iter()
        .filter_map(|env| Some((env["slug"].as_str()?, env["name"].as_str()?)))
        .collect::<HashMap<_, _>>();
    let mut candidates = Vec::new();
    let mut last_id: Option<Uuid> = None;
    loop {
        let chunk = db::query!("SELECT id, CAST(created_at AS TEXT) AS created_at,
            manifest ->> 'name' AS name, manifest ->> 'environment' AS environment, manifest ->> 'operation' AS operation,
            manifest ->> 'suite_release' AS suite_release, CAST(manifest -> 'policy' AS TEXT) AS policy
            FROM runs WHERE project_id = {project} AND (CAST({last_id} AS TEXT) IS NULL OR id > {last_id})
            ORDER BY id LIMIT {PAGE_SIZE}").select_as::<Run>().await?;
        let Some(last) = chunk.last() else { break };
        last_id = Some(last.id);
        let attempts = if sort.key == SortKey::Status {
            jobs_for(project, &chunk, false).await?
        } else {
            BTreeMap::new()
        };
        for run in chunk {
            let value = run.sort_value(
                sort.key,
                &names,
                attempts.get(&run.id).map(Vec::as_slice).unwrap_or_default(),
            )?;
            candidates.push(Candidate {
                id: run.id,
                created_at: run.created_at,
                value,
            });
        }
    }
    candidates.sort_unstable_by(|left, right| {
        sort.compare(&left.value, &right.value)
            .then_with(|| right.created_at.cmp(&left.created_at))
            .then_with(|| right.id.cmp(&left.id))
    });
    let offset = usize::try_from(offset).unwrap_or(usize::MAX);
    let ids = candidates
        .into_iter()
        .skip(offset)
        .take((PAGE_SIZE + 1) as usize)
        .map(|item| item.id)
        .collect::<Vec<_>>();
    if ids.is_empty() {
        return Ok(Vec::new());
    }
    let mut runs = db::query!(
        "SELECT id, CAST(created_at AS TEXT) AS created_at,
        manifest ->> 'name' AS name, manifest ->> 'environment' AS environment, manifest ->> 'operation' AS operation,
        manifest ->> 'suite_release' AS suite_release, CAST(manifest -> 'policy' AS TEXT) AS policy
        FROM runs WHERE project_id = {project} AND id IN ({...ids})"
    )
    .select_as::<Run>()
    .await?
    .into_iter()
    .map(|run| (run.id, run))
    .collect::<HashMap<_, _>>();
    Ok(ids.into_iter().filter_map(|id| runs.remove(&id)).collect())
}

async fn jobs_for(project: Uuid, runs: &[Run], include_reasons: bool) -> laravel::Result<BTreeMap<Uuid, Vec<Value>>> {
    if runs.is_empty() {
        return Ok(BTreeMap::new());
    }
    let run_ids = runs.iter().map(|run| run.id).collect::<Vec<_>>();
    let rows = db::query!(
        "SELECT run_id, scenario_id, case_id, status,
        CASE WHEN {include_reasons} AND status = 'fail' THEN substr(reason, 1, 768) ELSE NULL END AS reason
        FROM jobs WHERE project_id = {project} AND run_id IN ({...run_ids}) ORDER BY attempt, id"
    )
    .select()
    .await?;
    let mut jobs: BTreeMap<Uuid, Vec<Value>> = BTreeMap::new();
    for row in rows {
        jobs.entry(row.try_get("run_id")?).or_default().push(json!({
            "scenario_id": row.try_get::<String>("scenario_id")?, "case_id": row.try_get::<Option<String>>("case_id")?,
            "status": row.try_get::<String>("status")?, "reason": row.try_get::<Option<String>>("reason")?,
        }));
    }
    Ok(jobs)
}

fn triage<'a>(status: &str, gate: Option<&'a Value>, jobs: &[Value]) -> Option<&'a str> {
    match status {
        "unverified" => return Some("No verifiable verdict"),
        "fail" => {}
        _ => return None,
    }
    if let Some(reason) = gate.and_then(|gate| gate["reasons"][0].as_str()) {
        return Some(reason.trim_end_matches('.'));
    }
    for job in jobs.iter().filter(|job| job["status"] == "fail") {
        let Some(reason) = job["reason"].as_str() else { continue };
        for (marker, summary) in [
            (
                "; reason: check failed: an agent reply contains ",
                "Expected text missing from agent replies",
            ),
            (
                "; reason: check failed: no agent reply contains ",
                "Prohibited text appeared in an agent reply",
            ),
            (
                "; reason: check failed: snapshot ",
                "Recorded state differed from the expected state",
            ),
            (
                "; reason: check failed: tools ran in order: ",
                "Tool execution order did not match",
            ),
            ("; reason: check failed: tool ", "Tool check failed"),
            ("; reason: check failed: ", "Deterministic check failed"),
            ("; judge score ", "Judge score below the required threshold"),
            ("; criterion failed: ", "Judge criterion failed"),
        ] {
            if reason.contains(marker) {
                return Some(summary);
            }
        }
        if reason == "registered pytest suite reported a failed test; see pytest-output.txt" {
            return Some("A test in the registered suite failed");
        }
    }
    Some("No failure summary available")
}

fn natural_cmp(left: &str, right: &str) -> Ordering {
    let mut left = left.as_bytes();
    let mut right = right.as_bytes();
    loop {
        left = left.trim_ascii_start();
        right = right.trim_ascii_start();
        let (Some(a), Some(b)) = (left.first(), right.first()) else {
            return left.is_empty().cmp(&right.is_empty()).reverse();
        };
        let order = if a.is_ascii_digit() && b.is_ascii_digit() {
            let (a, rest_left) = left.split_at(left.iter().take_while(|byte| byte.is_ascii_digit()).count());
            let (b, rest_right) = right.split_at(right.iter().take_while(|byte| byte.is_ascii_digit()).count());
            left = rest_left;
            right = rest_right;
            if a.starts_with(b"0") || b.starts_with(b"0") {
                a.cmp(b)
            } else {
                a.len().cmp(&b.len()).then_with(|| a.cmp(b))
            }
        } else {
            left = &left[1..];
            right = &right[1..];
            a.to_ascii_lowercase().cmp(&b.to_ascii_lowercase())
        };
        if order != Ordering::Equal {
            return order;
        }
    }
}
