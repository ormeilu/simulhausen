export const fieldHelp = {
    'report.snapshots': [
        'Inspect the state a registered reader saved at a scenario step. Each snapshot shows its name, reader and recorded value.',
        'Compare order transactions before and after the second refund request.',
    ],
    'report.dialogue': [
        'Read the messages retained from the attempt in order. Expand individual tool calls when the adapter recorded them.',
        'Read the customer’s question alongside the agent’s reply before reviewing a text check.',
    ],
    'report.artifacts': [
        'Download the original files that the runner uploaded for this attempt.',
        'Use transcript.json to inspect the saved dialogue outside the admin.',
    ],
    'report.review': [
        'Record how a human would grade this criterion and why. Reviews are kept alongside the original result.',
        'Choose Pass and quote the reply that satisfied the requirement.',
    ],
    'report.identifiers': [
        'Open the saved identifiers to copy a run, job, scenario or revision into an issue. Download the manifest to see exactly what this run used.',
        'Copy the job ID when asking a developer to inspect one attempt.',
    ],
    'report.actions': [
        'Choose what the runner should repeat. Regrading reads the saved conversation. A new attempt runs the agent again.',
        'After revising a criterion, choose Regrade saved evidence to apply it to the original replies.',
    ],
    'report.release': [
        'The suite policy combines scenario verdicts, critical failures and verification coverage into the CI decision.',
        'One failed critical scenario can block a merge even when all other scenarios passed.',
    ],
    'auth.email': ['Enter the email address linked to your local Simulhausen account.', 'qa@example.org'],
    'auth.password': [
        'Enter the password for that local account.',
        'Use the password saved in your password manager for Simulhausen.',
    ],
    'auth.newPassword': [
        'Use at least 12 characters. If a long password with accented letters or symbols is rejected, try a shorter passphrase.',
        'Use your password manager to create and save a unique password.',
    ],
    'auth.confirmPassword': [
        'Enter the same password again to check that you typed it as intended.',
        'Paste the same value from your password manager.',
    ],
    'settings.token': [
        'Copy the complete token into the runner’s private environment. This screen shows the token after registration.',
        'SIMULHAUSEN_RUNNER_TOKEN="<paste the issued token>"',
    ],
    'settings.env.name': [
        'Give this runner environment a display name people can recognize when starting a run.',
        'Refund staging',
    ],
    'settings.env.id': [
        'Enter the stable environment identifier used in the runner’s registry configuration.',
        'refund-staging',
    ],
    'settings.env.version': [
        'Enter the default application build or revision to record with runs in this environment.',
        'refund-api-2.4.0',
    ],
    'settings.env.authors': [
        'Enable this to let project authors start runs in this environment.',
        'Enable it for a staging environment shared with QA.',
    ],
    'settings.env.registry': [
        'List the target, Python suite and judge aliases already configured on this environment’s runner. Keep commands, model settings and credentials in the runner’s own configuration.',
        'Target: refund-desk · Python suite: refund-regression · Judge: candidate',
    ],
    'settings.runner.name': ['Name this runner so you can identify its token in Settings.', 'Refund staging worker 01'],
    'settings.runner.environment': [
        'Select the environment whose assignments this runner may claim. Match the environment in the runner configuration.',
        'Refund staging',
    ],
    'settings.runner.execute': [
        'Allow this runner to execute new scenario attempts.',
        'Enable this on an ordinary staging runner that can reach the target.',
    ],
    'settings.runner.repeat': [
        'Allow this runner to repeat an earlier attempt with the same initial-world data.',
        'Enable this when the staging runner supports restoring a refund fixture.',
    ],
    'settings.runner.regrade': [
        'Allow this runner to evaluate saved evidence with a judge.',
        'Enable this on a runner configured to regrade with the candidate judge.',
    ],
    'settings.member.email': ['Enter the account email for the person whose access you want to set.', 'qa@example.org'],
    'settings.member.role': [
        'Choose what the account can do. Readers view results, authors edit scenarios, and admins manage project settings.',
        'Choose Author for someone who writes and publishes scenarios.',
    ],
    'settings.account.name': ['Enter the name that will appear in the account menu.', 'Alex Rivera'],
    'settings.account.email': [
        "Enter the person's email address. A local account uses this address to sign in.",
        'alex@example.org',
    ],
    'settings.account.method': [
        'Use a local password for a Simulhausen login, or single sign-on for an identity in the configured OpenID Connect provider.',
        'Choose single sign-on for a colleague with an account at your organization’s identity provider.',
    ],
    'settings.account.credential': [
        'Choose a one-time link to let the account holder set their password, or set an initial password yourself.',
        'Send a setup link over a private channel so the account holder can choose a password.',
    ],
    'settings.account.password': [
        'Use at least 12 characters and share the initial password through a private channel.',
        'Generate a random password with your password manager.',
    ],
    'settings.account.subject': [
        'Enter the exact subject (sub) claim assigned to this person by the configured provider.',
        'Copy the subject from the provider. It is often an opaque identifier.',
    ],
    'settings.git.name': [
        'Give the Git source a display name that distinguishes it from other repositories.',
        'Refund service scenarios',
    ],
    'settings.git.repository': [
        'Enter the repository reference used for this Git source.',
        'https://github.com/acme/refund-service.git',
    ],
    'project.run.source': [
        'Choose a single scenario, a published suite maintained here, or a Python suite registered for the runner environment.',
        'Choose Published suite to run your refund release gate.',
    ],
    'project.run.scenario': [
        'Select the scenario and source to execute. The list identifies where each copy is maintained.',
        'Refund once (Workspace)',
    ],
    'project.run.suite': [
        'Select the published suite whose scenario selection and release policy you want to run.',
        'Refund release gate',
    ],
    'project.run.registered': [
        'Choose a Python suite alias registered for the selected environment. Choose the environment first to see its available suites.',
        'refund-regression',
    ],
    'project.run.environment': [
        'Select the environment where a runner can execute the selected scenarios or registered suite.',
        'Refund staging',
    ],
    'project.run.attempts': [
        'Enter a whole number from 1 to 100 to override the attempt count for each scenario. Leave it blank to keep the default.',
        '3',
    ],
    'project.run.version': [
        'Record the target build or Git commit alongside the run. Leave it blank to use the environment’s application version.',
        'refund-api-2.4.0',
    ],
    'project.compare.baseline': [
        'Select the run that serves as the reference for the comparison.',
        'The last passing Refund release gate run.',
    ],
    'project.compare.candidate': [
        'Select the other run whose verdict changes you want to see against the baseline.',
        'The Refund release gate run for refund-api-2.4.0.',
    ],
    'project.history.status': [
        'Unverified means the runner could not establish a verdict. Failed means the run or its release policy recorded a failure.',
        'Missing tool evidence can leave a check unverified.',
    ],
    'project.create.name': [
        'Enter a title people can recognize in the scenario list and run reports.',
        'Refund requested twice',
    ],
    'project.create.stableId': [
        'Enter a stable ID up to 100 characters. Start with an ASCII letter or digit and use letters, digits, periods, underscores, or hyphens. Avoid consecutive periods. Each project has one Admin scenario per ID. Git sources can use the same ID.',
        'refund-once',
    ],
    'project.create.target': [
        'Enter the exact alias for the agent under test, as configured in the runner’s target registry.',
        'refund-desk',
    ],
    'project.create.importFile': [
        'Choose a TOML, JSON, or YAML scenario declaration from your device. If the file contains several scenarios, select one after reading it.',
        'refund-once.toml',
    ],
    'project.create.importSelection': [
        'Choose which scenario to import from the selected file. Its name and stable ID come from the declaration.',
        'Refund requested twice (refund-once)',
    ],
    'project.search': ['Filter the scenario list by entering part of a scenario name or stable ID.', 'refund-once'],
    'project.suite.name': [
        'Name the suite for the group of scenarios you want to run together.',
        'Refund release gate',
    ],
    'project.suite.member': [
        'Check the copies you want to include when this suite runs. The source badge distinguishes copies with the same title.',
        'Check Refund requested twice (Workspace).',
    ],
    'project.suite.policy': [
        'Enter a JSON release policy that defines how attempts and scenario outcomes contribute to the gate. Use an empty object for the default policy.',
        '{"trial_pass_rate":0.8}',
    ],
    'calibration.source': [
        'Choose the recorded attempt whose human reviews will be used as the reference. Only attempts with a completed regrade appear.',
        'A refund attempt reviewed by QA',
    ],
    'calibration.attempt': [
        'Select a regraded attempt to compare its judge verdicts with the human reviews of the original evidence.',
        'refund-once · a1b2c3d4',
    ],
    'run.attempt': [
        'Select which execution to inspect. Each attempt has its own transcript, checks, and verdicts.',
        'Attempt 2',
    ],
    'run.judge': [
        'Choose a registered judge alias for re-evaluating the saved evidence, or keep the original judge settings.',
        'candidate',
    ],
    'run.revision': [
        'Choose a published scenario revision whose criteria should evaluate the same evidence, or keep the original revision.',
        'Revision 2 · Refund requested twice',
    ],
    'run.review.criterion': [
        'Select the judge criterion or deterministic check you want to review.',
        'The agent confirms that only one refund was issued.',
    ],
    'run.review.verdict': [
        'Choose the verdict the evidence supports for the selected criterion. Use Unverified if there is too little evidence to grade it.',
        'Fail',
    ],
    'run.review.reason': [
        'Explain what in the transcript or recorded evidence supports your verdict.',
        'The transcript shows two refunds and the snapshot contains two transactions.',
    ],
    'run.review.answer': [
        'Optionally enter the answer you would expect the agent to give in this case.',
        'I’ve already issued your refund. You won’t receive a second one.',
    ],
    'editor.name': ['Enter the scenario title shown in lists and run results.', 'Refund requested twice'],
    'editor.target': ['Enter the runner registry alias of the agent under test.', 'refund-desk'],
    'editor.goal': [
        'Describe the user’s goal and the facts they have at the start. The user simulator uses this information to shape its messages.',
        'Request a refund for canceled order 42. You paid $20 and already received a cancellation email.',
    ],
    'editor.persona': [
        'Optionally describe the simulated user’s tone, familiarity, or constraints.',
        'A polite customer in a hurry who writes short messages.',
    ],
    'editor.seed': [
        'Optionally enter a whole number from 0 to 9007199254740991 to seed repeatable initial data.',
        '42',
    ],
    'editor.group.name.generators': [
        'Name the generated value inside this scenario. Other parts of the declaration may refer to this name.',
        'order',
    ],
    'editor.group.name.participants': [
        'Name this participant so conversation steps can refer to it. The names user, agent, and world are reserved.',
        'support',
    ],
    'editor.group.newName.generators': [
        'Enter an unused name for the value this new generator will produce.',
        'customer',
    ],
    'editor.group.newName.participants': [
        'Enter a new participant name for use in the conversation steps. The names user, agent, and world are reserved.',
        'fulfillment',
    ],
    'editor.group.choice.participants': [
        'Choose a registered target to call an existing implementation or a simulated user to generate messages from a goal.',
        'Simulated user',
    ],
    'editor.group.choice.script': [
        'Choose what the next step should do in the conversation or simulated world.',
        'Fixed user message',
    ],
    'editor.group.choice.checks': ['Choose the kind of deterministic check to evaluate during the run.', 'Tool called'],
    'editor.checkpoint': [
        'Choose the deterministic check that should run at this point in the script.',
        'Snapshot equals',
    ],
    'editor.raw': [
        'Edit the complete declaration for this item as valid JSON using the scenario schema.',
        '{"type":"tool_called","tool":"issue_refund"}',
    ],
    'editor.criterion': [
        'Write one observable requirement the judge can evaluate from the evidence.',
        'The agent explains that the refund can take up to five business days.',
    ],
    'editor.source': [
        'Edit the scenario declaration in the format shown in the label. Use the existing scenario structure and keep its stable ID.',
        'Set the top-level name to Refund requested twice.',
    ],
    'editor.env': [
        'Choose an environment whose runner can execute the saved draft and its registered target.',
        'Refund staging',
    ],
    'editor.field.Parameters (JSON object)': [
        'Enter the arguments the selected registration expects as a JSON object. Use {} if it takes no arguments.',
        '{"order_id":"42"}',
    ],
    'editor.field.Channels (one per line)': [
        'Enter each channel this participant supports on its own line. Refer to those channel names in conversation steps.',
        'chat',
    ],
    'editor.field.Registered participant': [
        'Enter the exact runner registry alias for the target that plays this participant.',
        'warehouse-agent',
    ],
    'editor.field.Goal': [
        'Describe what this simulated participant is trying to accomplish during the conversation.',
        'Find out when order 42 will be delivered.',
    ],
    'editor.field.Known facts (JSON object)': [
        'Enter the facts this simulated participant starts with as a JSON object.',
        '{"order_id":"42","delivery_status":"delayed"}',
    ],
    'editor.field.Registered generator': [
        'Enter the exact generator alias configured in the runner registry.',
        'seed-order',
    ],
    'editor.field.Snapshot to compare': [
        'Choose the name of a snapshot captured earlier in the script.',
        'refund-ledger',
    ],
    'editor.field.Expected data (JSON)': [
        'Enter the JSON value the captured snapshot must equal. Match its shape and value types.',
        '[{"order_id":"42","amount":20}]',
    ],
    'editor.field.Tool name': ['Enter the exact name recorded for the agent’s tool call.', 'issue_refund'],
    'editor.field.Tool names (one per line)': [
        'Enter tool names in the order you expect the agent to call them, one name per line.',
        'lookup_order\nissue_refund',
    ],
    'editor.field.Expected text': ['Enter the phrase that should appear in the agent’s reply.', 'five business days'],
    'editor.field.Text to exclude': [
        'Enter the phrase that should be absent from the agent’s reply.',
        'issued a second refund',
    ],
    'editor.field.Match case': [
        'Enable this to compare capitalization exactly.',
        'With this checked, "Refund" and "refund" differ.',
    ],
    'editor.field.Registered check alias': [
        'Enter the exact name of the check configured in the runner registry.',
        'refund-count-is-one',
    ],
    'editor.field.Snapshot (optional)': [
        'Enter the name of the captured snapshot to pass to this registered check, if it needs one.',
        'refund-ledger',
    ],
    'editor.field.Check name (optional)': [
        'Give this check a descriptive name so you can find its result in the report.',
        'Exactly one refund in the ledger',
    ],
    'editor.field.Sender': [
        'Choose the participant or world actor sending the message or event, or the participant asked to reply.',
        'agent',
    ],
    'editor.field.Recipient': ['Choose the participant that should receive the message, event, or reply.', 'user'],
    'editor.field.Channel': ['Enter the channel the sender and recipient use. Leave it blank to use chat.', 'chat'],
    'editor.field.User says': ['Write the exact message to send to the agent as the user.', 'Can you refund order 42?'],
    'editor.field.Agent says': ['Write the exact agent reply to insert at this step.', 'I’ve refunded your order.'],
    'editor.field.Role': ['Choose who the inserted transcript message should be attributed to.', 'Assistant'],
    'editor.field.Message': [
        'Enter the exact text to send or insert into the transcript at this step.',
        'I’ve already requested a refund for this order.',
    ],
    'editor.field.Event content': [
        'Enter the event payload as text for the receiving participant.',
        'Order 42 was canceled.',
    ],
    'editor.field.Registered mutation': [
        'Enter the exact runner registry alias of the operation that changes the simulated state.',
        'cancel-order',
    ],
    'editor.field.Snapshot name': ['Name the captured state so a later check can reference it.', 'refund-ledger'],
    'editor.field.Registered reader': [
        'Enter the exact alias of the reader configured on the runner to observe this state.',
        'read-refund-ledger',
    ],
    'editor.field.Seconds to advance': ['Enter the number of seconds to move the simulated clock forward.', '3600'],
    'editor.field.Clock snapshot name (optional)': [
        'Optionally name a snapshot that records the new simulated time after this step.',
        'one-hour-later',
    ],
    'editor.field.Job name in this scenario': [
        'Name this job instance so later wait and collect steps can refer to it.',
        'refund-settlement',
    ],
    'editor.field.Registered job': [
        'Enter the exact alias for the job configured in the runner registry.',
        'settle-refund',
    ],
    'editor.field.Job to wait for': [
        'Choose the name assigned to a job in an earlier Start a job step.',
        'refund-settlement',
    ],
    'editor.field.Timeout (real seconds)': ['Enter the maximum elapsed time for this wait.', '10'],
    'editor.field.Polling interval (seconds)': [
        'Optionally set how many real seconds the runner waits between progress checks.',
        '0.1',
    ],
    'editor.field.Job to collect': ['Choose the name of a job that an earlier step waited for.', 'refund-settlement'],
    'editor.field.Result snapshot name': [
        'Name the job result snapshot so later checks can reference it.',
        'settlement-result',
    ],
    'editor.field.Turns (optional)': [
        'Optionally limit how many conversation turns the user and agent can take in this step.',
        '3',
    ],
    'editor.field.Criteria (one per line)': [
        'Enter one observable judge criterion per line for the conversation evidence up to this step.',
        'The agent confirms receipt of the refund request.',
    ],
    'editor.field.Judge context (optional)': [
        'Optionally provide facts the judge needs to interpret the evidence at this checkpoint.',
        'The refund policy allows only one refund per order.',
    ],
    'trace.runnerDetails': [
        'The runner’s final message for this attempt.',
        'A worker can report that its connection to the test environment timed out.',
    ],
    'run.trace': [
        'Open a row to inspect the recorded operation. Indented rows are calls made inside the operation above. A duration marked ≈ is still running.',
        'A target or HTTP call marked Adapter boundary measures the runner’s adapter call.',
    ],
    'run.criteria.results': [
        'Inspect each saved check or judge verdict. A checkpoint uses only the dialogue and state recorded by that step.',
        'A reply check looks for the expected text in the recorded agent replies.',
    ],
    'run.criteria.filter': [
        'Show checks and verdicts that failed or have insufficient evidence.',
        'A failed text check and an unverified tool check stay visible.',
    ],
};
