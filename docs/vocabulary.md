# Vocabulary

Every platform an MSP runs names things differently, and the same word means different things
on different platforms. `mspcrosswalk` fixes one meaning per term, everywhere in the library,
before any model is written. This page is that table.

## Rules

1. **Use the most common term** across the supported platforms.
2. **Never cross terms.** One term, one meaning. An archetype maps only to the same concept on
   another platform, never to a neighbouring one.
3. **When a word means different things on different platforms,** either claim it for its
   dominant meaning and give the others their own terms (*user* means an identity account; MSP
   staff are *technicians*), or drop it (*site*). Rule 2 beats rule 1.

## Archetypes built so far

| Term | Code | Status |
|---|---|---|
| Company | `Company` | Built |
| Subunit | `Subunit` | Built |
| Device | `Device` | Built |
| Location, Tenant, Configuration item, Contact, User, Technician, Contract, Licence, Ticket, Event, Alert, Application | | Defined here; not built yet |

Native names below are object names only. Platform field names are left to the mappers.

## The terms

### Company

An organisation the MSP holds a record for: a client, a prospect, a vendor, or the MSP itself.

- **Not to be confused with:** *tenant* (an identity platform instance a company owns),
  *location* (a physical place a company has), *technician* (MSP staff).
- **Role, not archetype:** "customer" is a role a company plays, so it is `Company.role`
  (`client`, `vendor`, `prospect`, `self`). The MSP's own stack is a company with role `self`.

| Platform | Native name | Notes |
|---|---|---|
| Autotask | Companies | Includes vendors, prospects and the MSP's own company |
| ConnectWise Manage | Company | Same breadth as Autotask |
| CloudRadial | company | Clients only; company groups group them |
| IT Glue | organizations | Includes the MSP's own organisation |
| ThreatLocker | Organization | Parent (MSP) and child (managed) organisations. A company, **not** a tenant |
| N-central | Customer | Under a service organisation; its sites are subunits |
| Datto RMM | (none) | Datto sites are subunits, each linked to a company |
| AvePoint | Customer | Holds one or more Microsoft 365 tenants |

**Relationships:** a company has many subunits, locations, devices, contacts, contracts and
tenants.

### Subunit

A subdivision of a company that holds devices, defined however the MSP chooses: an office, a
device class, a department, anything.

- **Not to be confused with:** *location* (always a physical place). A subunit *may* be one.
- **Fields:** a nullable `kind` (`location`, `device_class`, `department`, `other`) for what the
  MSP means by it, an optional `parent` subunit for nesting, an optional `location_id`.

| Platform | Native name | Notes |
|---|---|---|
| Datto RMM | site | Always a subunit. A company with three Datto sites has three subunits |
| N-central | Site | The third level of service organisation → customer → site |

**Relationships:** belongs to one company (a role-tagged, one-to-many link: one company, many
subunits); may have a parent subunit; has many devices.

**Why "subunit":** "site" means different things on different platforms, "group" is taken, and
"division", "department" and "branch" all imply something. "Subunit" is deliberately generic.

### Location

A physical place belonging to a company: an office, a branch, a data centre.

| Platform | Native name |
|---|---|
| Autotask | CompanyLocations (and InternalLocations for the MSP's own offices) |
| IT Glue | locations |

### Tenant

One instance of an identity, email and productivity platform: a Microsoft 365 or Google
Workspace tenant. A company can own several. A ThreatLocker or IT Glue organisation is never a
tenant.

| Platform | Native name |
|---|---|
| CloudRadial | Microsoft 365 tenant |
| AvePoint | customer tenant |
| CIPP | tenant (the platform's core unit) |

### Device

A physical or virtual machine an agent or scanner observes directly: a workstation, server,
network device, printer or hypervisor host.

- **Not to be confused with:** *configuration item* (a record that may describe a device).

| Platform | Native name | Notes |
|---|---|---|
| Datto RMM | device | |
| N-central | Device | Hardware detail comes from a per-device assets call |
| ThreatLocker | Computer | Agent-protected endpoints only; serial not always present |
| CloudRadial | endpoint | Agent-reported |

**Relationships:** belongs to one company, and to a subunit where the RMM has one; may be
described by configuration items.

### Configuration item

A documented asset record in a PSA or documentation platform. It often describes a device, but
it can also be a licence, a domain, a certificate or anything else tracked as an asset. Map one
to a device only when its type is device-like, by the MSP's own rule.

| Platform | Native name |
|---|---|
| Autotask | ConfigurationItems |
| ConnectWise Manage | Configuration |
| IT Glue | configurations |

### Contact

A person at a company whom the MSP deals with, with or without a login anywhere. Not a *user*
(an identity account) or a *technician* (MSP staff). May correspond to one user, matched by
email.

| Platform | Native name |
|---|---|
| Autotask | Contacts |
| ConnectWise Manage | Contact |
| IT Glue | contacts |

### User

An identity account a person signs in with, identified by UPN or email, normally inside a
tenant. In this library, "user" always means this.

| Platform | Native name | Notes |
|---|---|---|
| CloudRadial | user | Client end users |
| CIPP | users | Microsoft 365 users |
| N-central, Datto RMM | last logged-on user | A string on a device, not an object |

### Technician

A member of the MSP's own staff, as an account on a platform. Several platforms call these
"users"; here they are technicians.

| Platform | Native name |
|---|---|
| Autotask | Resources |
| ConnectWise Manage | Member |
| Datto RMM | account users |
| IT Glue | users |

### Contract

A billing agreement between the MSP and a company, with the units being billed. Its units are
what [count reconciliation](recipes/count-reconciliation.md) compares `count_by` results with.

| Platform | Native name |
|---|---|
| Autotask | Contracts |
| ConnectWise Manage | Agreement |

### Licence

A software subscription seat assigned to a user or tenant. Code spells it `license`, matching
every API.

### Ticket

A unit of service work in a PSA. Never an RMM *alert*: an alert becomes a ticket only through an
integration.

### Event

An immutable record that something happened, at a point in time, to a subject (a device, user,
technician, tenant or company). Security decisions (a ThreatLocker allow or deny), audit log
entries and webhook payloads are events. Events are high-volume, never stored in the identity
table, and fetched only through explicit helpers.

### Alert

An event raised by monitoring tooling that also has a lifecycle: open until resolved. Modelled
as an event plus a lifecycle facet, not a separate tree. "Alarm" is a synonym.

### Application

A piece of software installed on a device, as reported by an inventory: name, publisher,
version. A ThreatLocker "application" is an allow-list definition, not an installation, so it is
not this concept.

## Words we don't use

These mean different things on different platforms. None becomes an archetype or field name
without qualification.

| Word | Why |
|---|---|
| **Site** | A top-level device container on one RMM, a child of a customer on another, a company address on a PSA. RMM sites are subunits |
| **Organization** | A company on some platforms, an org-chart level on others |
| **Application** (unqualified) | An installation on RMMs; an allow-list definition on ThreatLocker |
| **Job** | An automation run, a backup job, a scheduled task, depending on platform |
| **Configuration** (unqualified) | An asset record or plain settings. Always "configuration item" |
| **Account** | The MSP's own RMM tenant on one platform; a billing account elsewhere |

## Not yet

Documents, passwords, flexible assets, patches, projects, quotes and opportunities, approval
requests and backup jobs exist on several platforms but get no archetype in this version.
