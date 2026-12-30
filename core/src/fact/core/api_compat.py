"""
The API's compatibility level with older worker generations: a change after which the API refuses them bumps it.

Two generations share one API: when `fact dev --follow` upgrades, the API restarts from the new pin while the older
generation's worker drains its runs against it. A change whose API refuses that worker's calls (a route it calls
removed or renamed, a payload it sends rejected, auth it does not send, as #237's auth on every route) leaves its runs
unable to record anything. Such a change adds 1 to `API_COMPAT`: the follower (`fact.core.migration_rules`,
`breaking_between`) reads it from both pins, as source, and treats an upgrade across a different value like one across
a breaking migration (`fact.cli.breaking`). Keep it a literal integer.
"""

# 7: each project's runs moved to its own Temporal namespace (`fact.core.temporal_namespaces`): the new API no longer
# reaches the older generation's runs, still in the factory's namespace, and its foreman would take them for lost
# 8: the `onboard` workflow no longer activates the project: the route it called is gone
# 9: fact's built-in workflows run as their project's runs: a runner's Temporal token no longer names the factory's
# namespace, and the older generation's AI edits, runs of the factory on a project's pool, get no token of that pool
# 10: a run's pool is chosen at each grant, and `slot_granted` names it: an older generation's run takes no argument
# there and goes on preparing its workspaces on the pool it started on
# 11: no factory project and no control worker: the older generation's control worker would register the factory project
# again, and the fire and upgrade routes it calls take a runner's pool token now
# 12: a comparison is of setups: its data for the analysis names them and their reference, no longer its variants, and an
# older generation's analysis would record a report, ranked by variant, that this version cannot read
# 13: a good end is no notification type any more: the API refuses what an older generation's run sends as it ends well
API_COMPAT = 13
