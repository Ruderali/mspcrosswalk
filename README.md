# mspcrosswalk

Cross-platform identity mapping and typed archetypes for MSP tooling.

Every platform an MSP runs has its own ID for the same client and the same machine: the PSA
company ID, the RMM customer and site IDs, the security agent's organisation ID, the
documentation platform's configuration ID. `mspcrosswalk` keeps one identity table across all
of them, and turns each platform's records into shared, typed models, so you can ask for one
device and get everything the estate knows about it, with every value's source.

- **Identity table.** An `Entity` (company, subunit, device or user) holds one `PlatformRef` per
  platform record: native ID, name, loose attributes and a typed record.
- **Archetypes built from facets.** `Company`, `Subunit` and `Device`, each a small core plus
  optional facets (`Hardware`, `OperatingSystem`, `NetworkInterfaces`, `Agent`, `Firmware`,
  `Address`). Every field is nullable; unmapped vendor fields travel in a per-platform raw tail.
- **Lookups with precedence.** `cw.get_device(ncentral="123")`: the platform you look up by wins;
  other platforms only fill gaps, in an order you choose; every disagreement is reported.
- **Matching.** Exact cross-IDs, normalised company names and shared domains for companies;
  serial and MAC for devices. Fuzzy names and hostnames are only ever suggestions. Human
  confirmations and rejections are stored, so a rebuilt table remembers them.
- **Serialisation.** Every model has `to_dict` / `from_dict` / `to_json` / `from_json`, JSON-safe,
  versioned (`_type`, `_v`) and lossless.
- **Mappers** from the clients' own models: N-central, ConnectWise Manage, ThreatLocker,
  CloudRadial and AvePoint, as optional extras.
- **Bring your own storage.** `MappingStore` is the interface, `MemoryStore` the default, and a
  contract test suite proves any store you write. SQLite and JSON-in-git stores are
  [recipes](docs/recipes/README.md).

The core is standard library only. Python 3.9+.

## Plumbing, not water features

`mspcrosswalk` is a library, not a platform. It provides what every MSP would otherwise build the
same way: identity mapping, typed models, mappers, cheap lookups and serialisation. Anything two
competent MSPs would build differently (reports, migrations, storage lifecycle, access control,
deciding which platform is the source of truth) is yours, and the [recipes](docs/recipes/README.md)
show how to build it on top.

- **The source of truth is the caller's call**, made per lookup by choosing the anchor.
- **Empty fields stay empty.** The library fills what platforms reliably provide, lets you fill
  the rest by hand, and passes everything else through raw. It never invents data.
- **Storage is yours.** The library guarantees the shape of the data, never where it lives.

## Installation

```bash
pip install git+https://github.com/Ruderali/mspcrosswalk.git
```

With mappers (each pulls in its client library):

```bash
pip install "mspcrosswalk[ncentral] @ git+https://github.com/Ruderali/mspcrosswalk.git"
pip install "mspcrosswalk[mappers] @ git+https://github.com/Ruderali/mspcrosswalk.git"   # all
```

| Extra | Client | Maps |
|---|---|---|
| `ncentral` | [npycentral](https://pypi.org/project/npycentral/) | Customer → Company, Site → Subunit, Device → Device |
| `cwmanage` | [ConnectPyse-Manage](https://pypi.org/project/ConnectPyse-Manage/) | Company → Company, Configuration → Device |
| `threatlocker` | [threatlockerpy](https://github.com/Ruderali/threatlockerpy) | Organization → Company, Computer → Device |
| `cloudradial` | [cloudradialpy](https://github.com/Ruderali/cloudradialpy) | Company → Company, Endpoint → Device |
| `avepoint` | [avepointpy](https://github.com/Ruderali/avepointpy) | Customer → Company |

For development:

```bash
git clone https://github.com/Ruderali/mspcrosswalk.git
cd mspcrosswalk
python -m venv .venv
.venv/bin/pip install -e ".[dev]"   # .venv\Scripts\pip on Windows; includes every mapper
pytest
```

## Credentials

None. `mspcrosswalk` never calls a platform API. You fetch records with each platform's client,
which holds its own credentials, and hand the client's models to a mapper.

## Worked example

Map three platforms' records, link them, and look one device up across all of them:

```python
# nc, cr and tl are npycentral, cloudradialpy and threatlockerpy clients, set up as usual.
from mspcrosswalk import Crosswalk, ExactIdMatcher, default_matchers
from mspcrosswalk.mappers import cloudradial, ncentral, threatlocker

cw = Crosswalk(
    # N-central's customer externalId holds the PSA key that CloudRadial also stores
    matchers=[ExactIdMatcher("external_id", candidate_attr="psa_id"), *default_matchers()],
    fill_order=["cloudradial", "threatlocker"],   # gap-fillers, in order
)

# 1. Companies and sites. Names, domains and cross-IDs link them; fuzzy names only suggest.
cw.ingest(ncentral.company_ref(c) for c in nc.get_customers())
cw.ingest(ncentral.subunit_ref(s) for s in nc.get_all_sites())
cw.ingest(cloudradial.company_ref(c) for c in cr.list_companies())
result = cw.ingest(threatlocker.company_ref(o) for o in tl.list_organizations())
for s in result.needs_review:
    print(f"{s.ref.name!r} -> {s.candidate.name!r}  {s.matcher} {s.confidence:.2f}")
    # a human decides: cw.confirm(s) or cw.reject(s)

# 2. Devices. Serial and MAC link automatically; hostname-only matches are suggestions.
cw.ingest(ncentral.device_ref(d) for d in nc.get_devices())
cw.ingest(cloudradial.device_ref(e) for e in cr.list_endpoints())
cw.ingest(threatlocker.device_ref(c) for c in tl.list_computers())
cw.sync_relationships()   # subunit -> company, device -> subunit / company

# 3. One device, everything the estate knows.
device = cw.get_device(ncentral="1001")
device.hostname                         # 'ACME-PC01'
device.os.version                       # '23H2'
device.source_of("os.version")          # 'cloudradial'  (N-central's list call had none)
device.agent.agent_version              # '9.3.1'
device.sources["threatlocker"].hostname # ThreatLocker's own record, untouched
device.conflicts                        # [Conflict(path='hostname', kept='ncentral', other='cloudradial')]
device.unlinked_platforms               # []  (or the fill_order platforms it isn't on)
device.raw["ncentral"]["deviceClass"]   # unmapped vendor fields, per platform
```

### Precedence, in three rules

1. **The anchor wins, always.** `get_device(ncentral="123")` takes N-central's value for every
   field N-central fills. If N-central has no device 123 in the table, it raises `NotFoundError`;
   it never searches other platforms for something that might be what you meant.
2. **Other platforms only fill gaps, in order.** `fill_order` on the `Crosswalk` is the default;
   pass `fill_order=[...]` to a lookup to override it, or `[]` for the anchor alone. A platform
   the entity isn't linked on is skipped and listed in `unlinked_platforms`.
3. **Disagreements are reported, never resolved silently.** `field_sources` and
   `source_of(path)` say where each value came from, `sources[platform]` keeps every platform's
   full record, and `conflicts` lists the disagreements. A disagreement on an identity field
   (serial, MAC, a company's primary domain) also raises `IdentityConflictWarning`: it usually
   means two different things were linked by mistake.

There are no per-field rules ("warranty from IT Glue"); that's a
[recipe](docs/recipes/per-field-precedence.md) on `sources`.

### As a JSON-safe dict

For tool layers, HTTP handlers and anything else that wants plain data and explicit
parameters, `describe_device`, `describe_company` and `describe_subunit` return the same lookup
as a dict:

```python
from mspcrosswalk import describe_device

describe_device(cw, "ncentral", "1001")
# {'kind': 'device', 'entity_id': '...', 'anchor': {...}, 'merged': {...},
#  'field_sources': {...}, 'sources': {'ncentral': {...}, 'cloudradial': {...}},
#  'conflicts': [...], 'unlinked_platforms': []}
```

### Filling fields by hand

```python
device.set_field("hardware.warranty_expiry", "2028-06-30")         # on this object
cw.set_manual(device.entity_id, "hardware.end_of_support", "2031-01-14")   # persisted
cw.set_manual(device.entity_id, "ownership", "leased")
```

Manual values fill whatever gaps remain after every platform, with source `"manual"`.

### Finding and counting

`find_*` filters run against the identity table only (no API calls, no cache) and return entities:

```python
cw.find_companies(name_like="bcorp*")
cw.find_companies(linked_on="ncentral", not_linked_on="threatlocker")   # coverage gaps
cw.find_devices(ncentral_id="1001")
```

`count_by` counts refs by the company (or anything) they belong to, keyed on any platform:

```python
cw.count_by(rmm_device_refs, to="psa")    # {'100': 12, '102': 5, '__unmapped__': 1}
```

## Subunits and relationships

A subunit is a subdivision of a company that holds devices: an N-central site, a Datto site.
One company can have many. "This site belongs to this company" is a *relationship*, kept apart
from identity ("this IT Glue org *is* this PSA company"):

```python
cw.sync_relationships()                       # from the native IDs mappers record on refs
cw.relate(site_id, "company", company_id, role="primary")    # or by hand, with a role
cw.subunits_of(company_id)                     # every subunit of a company
cw.get_subunit(ncentral="501").company_id      # canonical company ID
```

## Matching

For each ref passed to `Crosswalk.ingest()`:

1. Already mapped: refresh its name, attributes and record.
2. A human confirmed it matches a mapped ref before: link it.
3. Deterministic matchers all point at **one** entity with no ref on this platform yet: link it.
4. Otherwise, if any matcher found candidates: return them in `result.needs_review` and leave the
   ref unmapped. `cw.confirm(s)` or `cw.reject(s)`.
5. No candidates at all: create a new entity (or list it in `result.unmatched` with
   `create_unmatched=False`).

| Kind | Automatic | Suggestion only |
|---|---|---|
| Company | `ExactIdMatcher`, `NameMatcher` (drops "Pty Ltd", "Inc", punctuation, case), `DomainMatcher` | `FuzzyMatcher` |
| Subunit | `ExactIdMatcher` | `FuzzyMatcher` |
| Device | `SerialMatcher`, `MacMatcher` (placeholder serials and null MACs ignored) | `HostnameMatcher` (scored higher when both refs map to the same company) |

Hostnames get their own normaliser (`normalise_hostname`): the company-name normaliser would turn
`ACME-CO` into `acme`. Known false link: cloned virtual machines can share a serial. Reject the
pair and it stays apart.

`confirm()` and `reject()` store a `Decision`. Rejected pairs are never suggested again, and
confirmed pairs relink after the table is rebuilt from the platforms. **Persist decisions,
whatever store you use**: they are the one part of the table that can't be rebuilt.

## Serialisation

```python
data = device.to_dict()        # JSON-native: ISO datetimes, enum values, nested _type/_v
Device.from_dict(data) == device              # always
Model.from_json(device.to_json())             # dispatches on _type
```

`from_dict` refuses a payload of another type, a newer schema version, or unknown keys, with a
clear `ValidationError`. A snapshot is `json.dump([e.to_dict() for e in store.all()], f)`.

## Storage

`MemoryStore` is the default and the only store in the library. To keep the table somewhere,
implement `MappingStore` (entities, decisions and relationships) and prove it:

```python
from mspcrosswalk.testing import StoreContract

class TestMyStore(StoreContract):
    def make_store(self):
        return MyStore(...)       # fresh and empty
```

The suite checks the backend methods, that a ref never belongs to two entities, lossless round
trips of every model, and that decisions and relationships persist. See the
[SQLite](docs/recipes/sqlite-store.md) and [JSON-in-git](docs/recipes/json-file-store.md) recipes.

## Documentation

- [docs/vocabulary.md](docs/vocabulary.md): what every term means, and what each platform calls it.
- [docs/api-reference.md](docs/api-reference.md): every public class and function.
- [docs/recipes/](docs/recipes/README.md): stores, count reconciliation, per-field precedence,
  coverage and migration.
- [docs/agents.md](docs/agents.md): guidance for AI agents using this library.

## Changes in 0.3.1

Adds `describe_company`, `describe_device` and `describe_subunit`: lookups returned as JSON-safe
dicts, with explicit parameters for tool layers. Nothing else changed.

## Upgrading from 0.2

0.3 adds hardware-lifecycle fields: finer `DeviceType` values (laptop, desktop, firewall,
switch, router, wireless AP, UPS and more), `Device.ownership`, and `Hardware.purchase_date`,
`warranty_start`, `end_of_life` and `end_of_support`. `Device` and `Hardware` are now schema
version 2; version 1 payloads written by 0.2 load unchanged (`virtual` and `hypervisor` device
types become `virtual_machine` and `hypervisor_host`), and the old enum names still work.

## Upgrading from 0.1

0.2 is a breaking release. `SQLiteStore`, `JSONStore`, `reconcile()`, `counts_by_company()` and
the CSV helpers are gone: the stores and the reconciliation workflow are now recipes, and
`counts_by_company(refs, store, target_platform)` is `cw.count_by(refs, to=target_platform)`.
`MappingStore` gained abstract methods for decisions and relationships. Phase-one refs without
records still work: lookups build an archetype from the ref's name.

## Licence

MIT. See [LICENSE](LICENSE).
