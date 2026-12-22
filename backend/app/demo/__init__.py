"""The public demo (Phase 14): one-click guests, a wall around them and a scheduled reset.

Off unless ``FLOWOPS_DEMO_MODE`` is on. The design is in docs/architecture/05-security-approvals.md
§8; the parts are:

* ``schedule``: when the sample data is restored (a pure function of the clock);
* ``guests``: ``POST /auth/guest`` creates one throw-away account per visitor;
* ``access``: the routes a guest may call, everything else answers 403;
* ``sandbox``: what a guest typed never reaches records other visitors can read;
* ``reset``: marks an empty database as a demo and restores the sample data in marked ones.
"""
