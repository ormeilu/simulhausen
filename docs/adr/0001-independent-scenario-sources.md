# Let Git and the admin application own scenario revisions independently

Developers need a reviewable scenario alongside an application change. QA also needs to author, publish and schedule scenarios in teams that choose to keep them in the admin application. Give each source its own revision history, preserve scenario identity on export, and record the selected source and revision of every suite member when the run starts.

A Git-only publication flow would make QA wait for repository review even for an admin-owned nightly scenario. A service-only catalog would make a local Git checkout depend on a running service. Automatic synchronization would leave the winner of concurrent edits unclear.

Export creates a related copy. The suite owner can explicitly replace its member with that copy. Publishing a new admin revision during a run leaves the run pinned to its original selection. Git scenarios remain read-only in the admin application.
