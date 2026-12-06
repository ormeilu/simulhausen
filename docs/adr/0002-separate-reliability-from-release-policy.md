# Assess attempts per scenario before deciding the suite result

Teams need repeated trials to estimate reliability and an enforceable threshold for a suite with many ordinary scenarios. Aggregate valid attempts within each scenario, give each ordinary scenario one vote, and evaluate verification coverage separately. A critical product failure is sticky for the run, and an unverified required critical scenario blocks with its own reason.

Pooling attempts would give a scenario more influence each time someone increased its trial count. Retrying until the first pass would erase evidence that a critical invariant had been violated. Counting an unavailable judge as a product failure would direct the developer to fix the wrong system.

A suite warning is visible with a successful CI exit. A failing gate or an unrelated pytest failure still fails CI. Reports retain the attempt counts, unverified cases, policy thresholds and the rule that determined the decision.
