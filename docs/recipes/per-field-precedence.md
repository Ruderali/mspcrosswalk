# Recipe: per-field precedence

The library's precedence has exactly three rules: the anchor wins, `fill_order` fills gaps,
disagreements are reported. It deliberately has no "warranty from IT Glue, IP from the RMM"
rules: everyone's would differ, and rule tables grow into spaghetti.

You don't need the library for that. Every lookup keeps each platform's full record in
`sources`, so a per-field rule is a few lines on top:

```python
RULES = {
    "hardware.warranty_expiry": ["itglue", "cwmanage"],   # documentation is right about warranty
    "network.ip_addresses": ["ncentral", "datto"],        # the RMM is right about addresses
}

def apply_rules(model, rules=RULES):
    for path, platforms in rules.items():
        for platform in platforms:
            record = model.sources.get(platform)
            value = record.get_field(path) if record else None
            if value not in (None, "", []):
                model.set_field(path, value, source=platform)
                break
    return model

device = apply_rules(cw.get_device(ncentral="123", fill_order=["itglue", "cwmanage"]))
device.source_of("hardware.warranty_expiry")        # "itglue"
```

Remember that `sources` holds only the anchor and the `fill_order` platforms the entity is
linked on, so put every platform your rules mention in `fill_order`.

`conflicts` still describes the disagreements as the lookup found them, before your rules ran.
If you also want a record of what your rules overrode, compare `model.leaves()` before and after.
