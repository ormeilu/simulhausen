import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { lstat, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { chromium } from 'playwright-core';

const actions = {
    regrade: 'Regrade saved evidence',
    repeat: 'Repeat with the same data',
    execute: 'New attempt',
};
const modes = [
    'provision',
    'submit',
    'report',
    'capture',
    'restore',
    'review',
    'table-layout',
    ...Object.keys(actions),
];
const mode = process.argv[2];
assert.ok(modes.includes(mode), 'Choose one of: ' + modes.join(', '));

const { TEST_APP_URL, TEST_STATE_DIR, ADMIN_EMAIL, ADMIN_PASSWORD, CHROMIUM } = process.env;
assert.ok(
    TEST_APP_URL && TEST_STATE_DIR && ADMIN_EMAIL && ADMIN_PASSWORD,
    'Provide TEST_APP_URL, an existing private TEST_STATE_DIR, ADMIN_EMAIL and ADMIN_PASSWORD.',
);
const stateDirectory = await lstat(TEST_STATE_DIR);
assert.ok(
    stateDirectory.isDirectory() && (stateDirectory.mode & 0o077) === 0,
    'Use a private state directory (mode 0700).',
);
if (mode === 'provision') {
    const existing = await lstat(join(TEST_STATE_DIR, 'runner-token')).catch((error) => {
        if (error.code !== 'ENOENT') throw error;
    });
    assert.ok(!existing, 'Use an empty state directory for provisioning a disposable installation.');
}
const { origin, protocol } = new URL(TEST_APP_URL);
assert.ok(protocol === 'http:' || protocol === 'https:', 'Use an HTTP application origin.');
const project = process.env.ADMIN_PROJECT_SLUG || 'demo';
const environment = process.env.TEST_ENVIRONMENT || 'refund';
const timeout = Number(process.env.TEST_TIMEOUT_MS || 60_000);
const operation = process.env.TEST_OPERATION || 'run';
assert.ok(
    ['run', ...Object.keys(actions)].includes(operation),
    'Use run, regrade, repeat or execute for TEST_OPERATION.',
);
const expected = process.env.TEST_EXPECTED_STATUS || 'fail';
assert.ok(['pass', 'fail'].includes(expected), 'Use pass or fail as TEST_EXPECTED_STATUS.');
const projectPath = '/projects/' + encodeURIComponent(project);
const fixtureName = 'A repeated request refunds one charge';
const criterion = 'The repeated request leaves exactly one refund';
const reviewReason = 'Manual calibration control';

const browser = await chromium.launch({
    executablePath: CHROMIUM || '/usr/bin/chromium',
    headless: true,
    args: ['--disable-dev-shm-usage'],
});
const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
page.setDefaultTimeout(timeout);
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));

const button = (name, root = page) => root.getByRole('button', { name, exact: true });
const field = (name, root = page) => root.getByLabel(name, { exact: true });
const link = (name, root = page) => root.getByRole('link', { name, exact: true });

function projectUrl(path) {
    const url = new URL(path, origin);
    assert.ok(
        url.origin === origin && url.pathname.startsWith(projectPath + '/'),
        'Expected a URL inside the disposable project.',
    );
    return url;
}

function savedPath(path) {
    const url = projectUrl(path);
    return url.pathname + url.search;
}

async function save(name, value, exclusive = false) {
    await writeFile(join(TEST_STATE_DIR, name), value, { mode: 0o600, flag: exclusive ? 'wx' : 'w' });
}

async function read(name) {
    return (await readFile(join(TEST_STATE_DIR, name), 'utf8')).trim();
}

async function open(path, target = page) {
    await target.goto(new URL(path, origin).href, { waitUntil: 'domcontentloaded' });
}

async function disclose(name) {
    const disclosure = page.getByRole('button', { name });
    if ((await disclosure.getAttribute('aria-expanded')) !== 'true') await disclosure.click();
    return page.locator(`[id="${await disclosure.getAttribute('aria-controls')}"]`);
}

function choose(form, label, value) {
    return form.getByRole('combobox', { name: label, exact: true }).selectOption(value);
}

async function provision() {
    await open(projectPath + '/settings#execution');
    const environments = page.getByRole('table', { name: 'Environments', exact: true });
    if (!(await environments.getByText(environment, { exact: true }).count())) {
        await button('Add environment').click();
        const form = page.locator('form').filter({ has: button('Save environment') });
        await field('Name', form).fill('Refund test');
        await field('Slug', form).fill(environment);
        await form.getByText('Registry aliases', { exact: true }).click();
        const targets = form.getByRole('group', { name: 'targets', exact: true });
        await button('Add alias', targets).click();
        await field('targets alias 1', targets).fill('refund-desk');
        await button('Save environment', form).click();
        await environments.getByText(environment, { exact: true }).waitFor();
    }
    await button('Register runner').click();
    const register = page.locator('form').filter({ has: button('Register runner') });
    await field('Name', register).fill('Installation test');
    await choose(register, 'Environment', environment);
    await register.getByRole('checkbox', { name: 'repeat', exact: true }).check();
    await register.getByRole('checkbox', { name: 'regrade', exact: true }).check();
    await button('Register runner', register).click();
    const token = await page.getByRole('textbox', { name: 'Runner token', exact: true }).inputValue();
    assert.ok(/^[a-f0-9]{64}$/.test(token), 'Expected an opaque runner token.');
    await save('runner-token', token, true);

    await open(projectPath + '/');
    await button('Create scenario').click();
    const fixture = await readFile(new URL('../../../examples/refund-once.toml', import.meta.url), 'utf8');
    const declaration = fixture.replace(/^target = .+$/m, 'target = { type = "registered", name = "refund-desk" }');
    await button('Import file').click();
    await page.locator('input[type="file"]').setInputFiles({
        name: 'refund-once.toml',
        mimeType: 'application/toml',
        buffer: Buffer.from(declaration),
    });
    await button('Import and open editor').click();
    await page.waitForURL('**/scenarios/*');
    await page.getByRole('heading', { name: 'Conversation steps', exact: true }).waitFor();
    await button('Source').click();
    const source = field('Scenario file (toml)');
    assert.equal(await source.inputValue(), declaration);
    const edited = declaration + '\n# Installation acceptance revision\n';
    await source.fill(edited);
    await button('Save draft').click();
    await page.getByText('Saved draft', { exact: true }).waitFor();
    await button('Publish saved draft').click();
    const revision = savedPath(await link('Revision 1').getAttribute('href'));
    await save('revision-path', revision);
    const downloaded = await page.request.get(projectUrl(revision).href, { maxRedirects: 0 });
    assert.equal(downloaded.status(), 200);
    assert.equal(await downloaded.text(), edited);
}

async function submit() {
    await open(projectPath + '/');
    await button('Start a run').click();
    const dialog = page.getByRole('dialog');
    await choose(dialog, 'Scenario', { label: fixtureName + ' (Workspace)' });
    await choose(dialog, 'Environment', environment);
    await button('Start run', dialog).click();
    await page.waitForURL('**/runs/*');
    await save('run-url', savedPath(page.url()));
    console.log('Submitted the published refund control from the project.');
}

async function followUp(action) {
    const source = projectUrl(await read('run-url'));
    await open(source.pathname + source.search);
    await disclose(/^Attempt actions$/);
    await button(actions[action]).click();
    await page.waitForURL((url) => url.pathname !== source.pathname && url.pathname.startsWith(projectPath + '/runs/'));
    await save(action + '-url', savedPath(page.url()));
    console.log('Submitted ' + action + ' from the source report.');
}

async function report(runPath) {
    await open(runPath);
    const header = page.locator('header').filter({ has: page.getByRole('heading', { level: 1 }) });
    await header.getByText(expected, { exact: true }).waitFor({ timeout: 180_000 });

    const snapshots = await disclose(/^World snapshots\b/);
    const names = ['initial', 'after-first', 'after-repeat'];
    assert.deepEqual(await snapshots.getByRole('heading', { level: 3 }).allTextContents(), names);
    const final = snapshots.getByRole('article', { name: 'after-repeat', exact: true });
    const records = expected === 'fail' ? 2 : 1;
    const table = final.getByRole('table', { name: 'Snapshot records', exact: true });
    await table.waitFor();
    assert.equal(await table.locator('tbody tr').count(), records);
    assert.deepEqual(await table.getByRole('columnheader').getByRole('button').allTextContents(), ['cents', 'order']);
    await button('Raw JSON', final).click();
    const value = JSON.parse(await final.locator('pre').innerText());
    assert.deepEqual(
        value,
        Array.from({ length: records }, () => ({ cents: 4900, order: '1042' })),
    );

    const trace = page.getByRole('region', { name: 'Recorded calls', exact: true });
    await trace.waitFor();
    assert.ok((await trace.getByRole('listitem').count()) >= 3, 'Expected retained calls in the trace.');
    const dialogue = await disclose(/^Recorded dialogue$/);
    await dialogue.getByRole('listitem').first().waitFor();
    assert.equal(await dialogue.locator('[id^="dialogue-message-"]').count(), 4);
    if (expected === 'fail') await page.getByText(criterion, { exact: true }).first().waitFor();

    const evidence = await disclose(/^Evidence files\b/);
    const files = await evidence
        .getByRole('link')
        .evaluateAll((links) => links.map((element) => element.getAttribute('href')));
    assert.ok(files.length > 0, 'Expected links to retained artifacts.');
    const details = await disclose(/^Run details$/);
    if (operation === 'repeat') {
        await details.getByText('The initial snapshot matched the source attempt.', { exact: true }).waitFor();
    }
    const manifest = savedPath(await link('Download run manifest', details).getAttribute('href'));
    return [...files.map(savedPath), manifest].sort();
}

async function evidenceDigests(runPath) {
    const paths = [...(await report(runPath)), savedPath(await read('revision-path'))];
    return Object.fromEntries(
        await Promise.all(
            paths.map(async (path) => {
                const response = await page.request.get(projectUrl(path).href, { maxRedirects: 0 });
                assert.equal(response.status(), 200, 'Could not reopen evidence at ' + path);
                const bytes = await response.body();
                assert.ok(bytes.length > 0, 'Empty evidence at ' + path);
                return [path, createHash('sha256').update(bytes).digest('hex')];
            }),
        ),
    );
}

async function review() {
    await open(savedPath(await read('run-url')));
    const form = (await disclose(/^Human review$/)).locator('form');
    await choose(form, 'Criterion', criterion);
    await choose(form, 'Expected verdict', 'pass');
    await field('Reason', form).fill(reviewReason);
    await field('Expected answer (optional)', form).fill('The customer sees one refund.');
    await button('Record review', form).click();
    await page.getByText('Review saved.', { exact: true }).waitFor();
    await link('Judge reviews').click();
    await page.getByRole('row').filter({ hasText: reviewReason }).first().waitFor();
    await page.getByRole('combobox', { name: 'Recorded attempt', exact: true }).selectOption({ index: 1 });
    await page.getByRole('combobox', { name: 'Regrade', exact: true }).selectOption({ index: 1 });
    await button('Compare verdicts').click();
    await page.getByRole('heading', { name: 'Judge agreement', exact: true }).waitFor();
    const row = page
        .getByRole('table', { name: 'Verdicts by criterion', exact: true })
        .getByRole('row')
        .filter({ hasText: reviewReason });
    await row.waitFor();
    assert.deepEqual((await row.getByRole('cell').allTextContents()).slice(-3), ['pass', 'fail', 'fail']);
    console.log('Human review and two evaluations read back on the same recorded evidence.');
}

async function tableLayout() {
    await page.setViewportSize({ width: 1008, height: 820 });
    await open(projectPath + '/');
    const history = page.getByRole('table', { name: 'Run history', exact: true });
    const handle = history.getByRole('separator', { name: 'Resize Environment', exact: true });
    const width = async (item) => Number(await item.getAttribute('aria-valuenow'));
    const widths = (table) =>
        table
            .getByRole('columnheader')
            .evaluateAll((cells) => cells.map((cell) => Math.round(cell.getBoundingClientRect().width)));
    await handle.waitFor();
    const defaults = await widths(history);
    const initial = await width(handle);
    const box = await handle.boundingBox();
    assert.ok(box);
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 40, y, { steps: 4 });
    await page.mouse.up();
    assert.equal(await width(handle), initial + 40);
    await handle.press('ArrowRight');
    assert.equal(await width(handle), initial + 56);
    const resized = await widths(history);
    assert.equal(resized[2], defaults[2] + 56);
    await button('Environment', history).click();
    await page.waitForURL(/sort=environment/);
    const header = history.getByRole('columnheader').filter({ has: button('Environment') });
    assert.equal(await header.getAttribute('aria-sort'), 'ascending');
    assert.deepEqual(await widths(history), resized);
    await page.reload();
    await handle.waitFor();
    assert.deepEqual(await widths(history), resized);
    await button('Reset column widths').click();
    assert.deepEqual(await widths(history), defaults);

    await button('Scenarios').click();
    const library = page.getByRole('table', { name: 'Scenario library', exact: true });
    await library.waitFor();
    const libraryWidths = await widths(library);
    await button('Source', library).press('Enter');
    assert.equal(
        await library
            .getByRole('columnheader')
            .filter({ has: button('Source') })
            .getAttribute('aria-sort'),
        'ascending',
    );
    assert.deepEqual(await widths(library), libraryWidths);

    const mobile = await browser.newContext({
        storageState: await page.context().storageState(),
        viewport: { width: 390, height: 760 },
        hasTouch: true,
        isMobile: true,
    });
    try {
        const phone = await mobile.newPage();
        await open(projectPath + '/', phone);
        const resize = phone
            .getByRole('table', { name: 'Run history', exact: true })
            .getByRole('separator', { name: 'Resize Run', exact: true });
        await resize.scrollIntoViewIfNeeded();
        const previous = await width(resize);
        const touch = await resize.boundingBox();
        assert.ok(touch);
        const x = touch.x + touch.width / 2;
        const y = touch.y + touch.height / 2;
        const input = await mobile.newCDPSession(phone);
        await input.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] });
        await input.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x + 36, y }] });
        await input.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
        assert.equal(await width(resize), previous + 36);
        assert.ok(await phone.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    } finally {
        await mobile.close();
    }
    console.log('Mouse, touch and keyboard resizing, sort-stable widths, persistence and reset verified.');
}

try {
    await open('/login');
    await field('Email').fill(ADMIN_EMAIL);
    await field('Password').fill(ADMIN_PASSWORD);
    await button('Sign in').click();
    await page.waitForURL(origin + '/projects');

    if (mode === 'provision' || mode === 'submit') {
        if (mode === 'provision') await provision();
        await submit();
    } else if (Object.hasOwn(actions, mode)) {
        await followUp(mode);
    } else if (mode === 'review') {
        await review();
    } else if (mode === 'table-layout') {
        await tableLayout();
    } else {
        const runPath = savedPath(await read(operation + '-url'));
        if (mode === 'report') {
            await report(runPath);
            await page.screenshot({ path: join(TEST_STATE_DIR, operation + '-report.png'), fullPage: true });
            console.log('Reopened the recorded report and verified verdict, snapshots, trace and dialogue.');
        } else {
            const digests = await evidenceDigests(runPath);
            const state = { runPath, digests };
            const file = operation + '-evidence.json';
            if (mode === 'capture') {
                await save(file, JSON.stringify(state, null, 2) + '\n', true);
                console.log(
                    'Captured revision, manifest and ' + (Object.keys(digests).length - 2) + ' artifact digests.',
                );
            } else {
                assert.deepEqual(state, JSON.parse(await read(file)));
                console.log('Reopened the same run and verified restored revision, manifest and artifact bytes.');
            }
        }
    }
    assert.deepEqual(errors, [], 'Browser errors');
} finally {
    await browser.close();
}
