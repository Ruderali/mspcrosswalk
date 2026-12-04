# Recipe: stack coverage and migration backlogs

Both are views of the identity table, built from `find_*` filters. No API calls: the table
already knows which platforms each entity is linked on.

## Which clients are missing a platform?

```python
STACK = ["ncentral", "threatlocker", "itglue", "cloudradial"]

for platform in STACK:
    missing = cw.find_companies(linked_on="psa", not_linked_on=platform)
    print(f"{platform}: {len(missing)} clients without it")
    for e in missing:
        print("   ", e.name)
```

A coverage matrix is one more loop:

```python
rows = [
    {"company": e.name, **{p: p in e.platforms for p in STACK}}
    for e in cw.find_companies(linked_on="psa")
]
```

Devices work the same way: `cw.find_devices(linked_on="ncentral", not_linked_on="threatlocker")`
is every RMM-managed device without the security agent.

## Migration between RMMs

Moving from one RMM to another (say `oldrmm` to `ncentral`) is a backlog of entities linked on
one and not the other:

```python
backlog = cw.find_devices(linked_on="oldrmm", not_linked_on="ncentral")
done = cw.find_devices(linked_on=["oldrmm", "ncentral"])
```

A per-company progress report groups both by company:

```python
from collections import Counter

def company_of(entity, platform="oldrmm"):
    return cw.get_device(**{platform: entity.native_id(platform)}).company_id

todo = Counter(company_of(e) for e in backlog)
moved = Counter(company_of(e) for e in done)
for company_id in sorted(set(todo) | set(moved), key=str):
    name = cw.store.get(company_id).name if company_id else "(no company)"
    print(f"{name}: {moved[company_id]} moved, {todo[company_id]} to go")
```

And field conflicts between the old and new platform show what didn't come across cleanly:

```python
for e in done:
    d = cw.get_device(ncentral=e.native_id("ncentral"), fill_order=["oldrmm"])
    for path, kept, other in d.conflicts:
        print(e.name, path, d.sources[kept].get_field(path), "vs", d.sources[other].get_field(path))
```

The business-specific part of a migration (which old custom fields become which new custom
properties) stays in your code: read them from `d.raw["oldrmm"]`.
