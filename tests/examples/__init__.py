"""Contests of every kind that is really run somewhere, and cases that try one
thing each, with what the site must show for them.

`contests/<contest>/` holds its settings (`contest.yaml`, `tasks/`), who does
what when (`timeline.yaml`) and what must come of it (`expected.yaml`), all
worked out from the contest's published rules and not by this site. A time is
the contest's own, counted from its start, and `speed: 5` has five of its
seconds pass in a real one. `problems/` and `programs/` hold the tasks' files
and what is handed in, `workflows/` the workflows beside `sample-site`'s, and
`cases/<group>/cases.yaml` the cases. `limits.py` builds the cases at each limit
into `made/`.

`run.py` plays them on a running site (scripts/play-examples.py).
"""
