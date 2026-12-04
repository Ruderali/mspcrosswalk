"""Mapper tests. Inputs are built from each client's own model classes, so a breaking
change in a client's models fails here straight away. Each block skips if the client
isn't installed (``pip install -e .[mappers]`` installs them all)."""

from datetime import date, datetime, timezone

import pytest

from mspcrosswalk import (
    Company,
    Crosswalk,
    Device,
    DeviceType,
    EntityKind,
    ExactIdMatcher,
    Subunit,
    default_matchers,
)


def assert_round_trips(ref):
    assert type(ref).from_json(ref.to_json()) == ref


# -- N-central -----------------------------------------------------------------------


@pytest.fixture
def nc():
    pytest.importorskip("npycentral")
    from mspcrosswalk.mappers import ncentral

    return ncentral


def nc_device_payload(**overrides):
    payload = {
        "deviceId": 1001,
        "uri": "/api/devices/1001",
        "remoteControlUri": None,
        "sourceUri": None,
        "longName": "ACME-PC01",
        "deviceClass": "Workstations - Windows",
        "description": "Reception",
        "isProbe": False,
        "osId": "winnt",
        "supportedOs": "Microsoft Windows 11 Pro",
        "discoveredName": "acme-pc01",
        "deviceClassLabel": "Workstations - Windows",
        "supportedOsLabel": "Microsoft Windows 11 Pro",
        "lastLoggedInUser": "ACME\\jsmith",
        "stillLoggedIn": True,
        "licenseMode": "Professional",
        "orgUnitId": 501,
        "soId": 50,
        "soName": "MSP",
        "customerId": 100,
        "customerName": "Acme",
        "siteId": 501,
        "siteName": "Head office",
        "applianceId": 9,
        "lastApplianceCheckinTime": "2026-12-01T09:30:00Z",
    }
    payload.update(overrides)
    return payload


def test_ncentral_customer(nc):
    from npycentral.models import Customer

    customer = Customer.from_dict(
        {
            "customerId": "100",
            "customerName": "Acme Pty Ltd",
            "orgUnitType": "CUSTOMER",
            "parentId": "50",
            "externalId": "AT-42",
            "phone": "02 5550 0100",
            "street1": "1 Example St",
            "city": "Sydney",
            "stateProv": "NSW",
            "postalCode": "2000",
            "country": "AU",
            "soId": 50,
            "contactEmail": "it@acme.example",
        }
    )
    ref = nc.company_ref(customer)
    assert (ref.platform, ref.native_id, ref.kind) == ("ncentral", "100", EntityKind.COMPANY)
    assert ref.attributes == {"external_id": "AT-42"}
    c = ref.record
    assert isinstance(c, Company)
    assert c.name == "Acme Pty Ltd" and c.phone == "02 5550 0100"
    assert c.address.city == "Sydney" and c.address.region == "NSW"
    assert c.address.street2 is None
    assert c.raw["ncentral"]["contactEmail"] == "it@acme.example"
    assert "customerName" not in c.raw["ncentral"] and "_client" not in c.raw["ncentral"]
    assert_round_trips(ref)


def test_ncentral_site(nc):
    from npycentral.models import Site

    site = Site.from_dict({"siteId": "501", "siteName": "Head office", "parentId": "100"})
    ref = nc.subunit_ref(site)
    assert ref.kind is EntityKind.SUBUNIT and ref.attributes == {"company_id": "100"}
    assert isinstance(ref.record, Subunit) and ref.record.name == "Head office"
    assert ref.record.kind is None  # the MSP decides what a subunit means
    assert_round_trips(ref)


def test_ncentral_device_from_list_call(nc):
    from npycentral.models import Device as NcDevice

    ref = nc.device_ref(NcDevice.from_dict(nc_device_payload()))
    d = ref.record
    assert ref.native_id == "1001" and ref.name == "ACME-PC01"
    assert ref.attributes == {"company_id": "100", "subunit_id": "501"}
    assert d.hostname == "acme-pc01"
    assert d.device_type is DeviceType.WORKSTATION
    assert d.os.name == "Microsoft Windows 11 Pro"
    assert d.agent.last_user == "ACME\\jsmith"
    assert d.last_seen == datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
    assert d.serial is None and d.hardware is None  # assets weren't loaded
    assert d.raw["ncentral"]["deviceClass"] == "Workstations - Windows"
    assert "assets" not in d.raw["ncentral"]
    assert_round_trips(ref)


class _ExtraWithDevice:
    """Stands in for npycentral's ExtraData, whose constructor needs every asset list."""

    def __init__(self, device):
        self.device = device


def test_ncentral_device_with_loaded_assets(nc):
    from npycentral.models import Device as NcDevice
    from npycentral.models import DeviceAssets
    from npycentral.models import device_assets as m

    device = NcDevice.from_dict(nc_device_payload(siteId=None))
    device.assets = DeviceAssets(
        data=m.DeviceAssetsData(
            _extra=_ExtraWithDevice(
                m.DeviceDetailed.from_dict(
                    {
                        "customerid": "100",
                        "createdon": "2024-01-01",
                        "warrantyexpirydate": "2028-06-30",
                    }
                )
            ),
            os=m.OSBasic(reportedos="Windows 11", osarchitecture="64-bit", version="10.0.22631"),
            application=[],
            computersystem=m.ComputerSystemBasic(
                serialnumber="5CG1234",
                netbiosname="ACME-PC01",
                model="EliteDesk 800",
                totalphysicalmemory="17179869184",
                manufacturer="HP",
            ),
            networkadapter=[
                m.NetworkAdapter.from_dict(
                    {
                        "_index": 0,
                        "ipaddress": "10.0.0.5",
                        "description": "eth0",
                        "macaddress": "AA-BB-CC-DD-EE-01",
                    }
                )
            ],
            device=None,
            processor=m.ProcessorBasic.from_dict(
                {"name": "Intel Core i5", "numberofcores": "4", "numberofcpus": "1"}
            ),
        ),
        _links={},
    )
    ref = nc.device_ref(device)
    d = ref.record
    assert ref.attributes == {"company_id": "100"}
    assert d.serial == "5CG1234"
    assert (d.hardware.manufacturer, d.hardware.model) == ("HP", "EliteDesk 800")
    assert d.hardware.ram_bytes == 17179869184 and d.hardware.cpu == "Intel Core i5"
    assert d.hardware.warranty_expiry == date(2028, 6, 30)
    assert d.network.mac_addresses == ["aa:bb:cc:dd:ee:01"]
    assert d.network.ip_addresses == ["10.0.0.5"]
    assert d.os.name == "Microsoft Windows 11 Pro" and d.os.version == "10.0.22631"
    assert_round_trips(ref)


@pytest.mark.parametrize(
    "device_class, expected",
    [
        ("Servers - Windows", DeviceType.SERVER),
        ("Laptop - Windows", DeviceType.LAPTOP),
        ("Workstations - Windows", DeviceType.WORKSTATION),
        ("Desktop", DeviceType.DESKTOP),
        ("Virtual Machine", DeviceType.VIRTUAL_MACHINE),
        ("ESXi Host", DeviceType.HYPERVISOR_HOST),
        ("Printer", DeviceType.PRINTER),
        ("NAS Device", DeviceType.STORAGE),
        ("Switch/Router", DeviceType.SWITCH),
        ("Router", DeviceType.ROUTER),
        ("Firewall", DeviceType.FIREWALL),
        ("Wireless Access Point", DeviceType.WIRELESS_AP),
        ("UPS", DeviceType.UPS),
        ("Network Device", DeviceType.NETWORK),
        ("Mobile Device", DeviceType.MOBILE),
        ("Other", DeviceType.OTHER),
        ("Groups", None),  # whole words only: no "ups" inside "Groups"
        ("Mystery", None),
        (None, None),
    ],
)
def test_ncentral_device_types(nc, device_class, expected):
    assert nc.device_type(device_class) is expected


# -- ConnectWise Manage ----------------------------------------------------------------


@pytest.fixture
def cwm():
    pytest.importorskip("connectwise")
    from mspcrosswalk.mappers import cwmanage

    return cwmanage


def test_cwmanage_company(cwm):
    from connectwise.models import Company as CwCompany

    company = CwCompany.from_dict(
        {
            "id": 250,
            "name": "Acme Pty Ltd",
            "identifier": "ACME",
            "website": "https://acme.example",
            "phoneNumber": "0255500100",
            "addressLine1": "1 Example St",
            "city": "Sydney",
            "state": "NSW",
            "zip": "2000",
            "country": {"id": 1, "name": "Australia"},
            "status": {"id": 1, "name": "Active"},
            "deletedFlag": False,
        }
    )
    ref = cwm.company_ref(company)
    c = ref.record
    assert (ref.platform, ref.native_id) == ("cwmanage", "250")
    assert c.identifier == "ACME" and c.active is True and c.role is None
    assert c.address.country == "Australia" and c.address.postal_code == "2000"
    assert c.raw["cwmanage"]["status"] == {"id": 1, "name": "Active"}
    assert ref.attributes == {"identifier": "ACME", "website": "https://acme.example"}
    assert_round_trips(ref)


def test_cwmanage_configuration_as_device(cwm):
    from connectwise.models import Configuration

    config = Configuration.from_dict(
        {
            "id": 77,
            "name": "ACME-PC01",
            "company": {"id": 250, "name": "Acme"},
            "type": {"id": 3, "name": "Workstation"},
            "status": {"id": 1, "name": "Active"},
            "serialNumber": "5CG1234",
            "modelNumber": "EliteDesk 800",
            "manufacturer": {"id": 9, "name": "HP"},
            "warrantyExpirationDate": "2028-06-30T00:00:00Z",
            "installationDate": "2024-07-01T00:00:00Z",
            "osType": "Windows 11",
            "ipAddress": "10.0.0.5",
            "macAddress": "AABBCCDDEE01",
            "lastLoginName": "jsmith",
            "ram": "16 GB",
        }
    )
    ref = cwm.device_ref(config)
    d = ref.record
    assert ref.kind is EntityKind.DEVICE and ref.attributes == {"company_id": "250"}
    assert d.serial == "5CG1234" and d.hardware.manufacturer == "HP"
    assert d.hardware.warranty_expiry == date(2028, 6, 30)
    assert d.hardware.purchase_date == date(2024, 7, 1)  # no purchaseDate: installation
    assert d.network.mac_addresses == ["aa:bb:cc:dd:ee:01"]
    assert d.raw["cwmanage"]["type"]["name"] == "Workstation"
    assert d.raw["cwmanage"]["ram"] == "16 GB"
    assert_round_trips(ref)


# -- ThreatLocker ----------------------------------------------------------------------


@pytest.fixture
def tl():
    pytest.importorskip("threatlockerpy")
    from mspcrosswalk.mappers import threatlocker

    return threatlocker


def test_threatlocker_organization_and_computer(tl):
    from threatlockerpy.models import Computer, Organization

    org = Organization.parse({"organizationId": "b3f1-0001", "displayName": "Acme"})
    oref = tl.company_ref(org)
    assert (oref.native_id, oref.name, oref.record.name) == ("b3f1-0001", "Acme", "Acme")
    assert oref.record.raw["threatlocker"]["payload"]["displayName"] == "Acme"

    computer = Computer.parse(
        {
            "computerId": "c-9",
            "computerName": "ACME-PC01",
            "organizationId": "b3f1-0001",
            "action": "Secure",
            "threatLockerVersion": "9.3.1",
            "lastCheckin": "2026-12-01T09:30:00Z",
        }
    )
    cref = tl.device_ref(computer)
    d = cref.record
    assert cref.attributes == {"company_id": "b3f1-0001"}
    assert d.hostname == "ACME-PC01" and d.serial is None
    assert d.agent.agent_version == "9.3.1"
    assert d.last_seen == datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
    assert d.raw["threatlocker"]["mode"] == "Secure"
    assert_round_trips(oref)
    assert_round_trips(cref)


# -- CloudRadial -----------------------------------------------------------------------


@pytest.fixture
def cr():
    pytest.importorskip("cloudradialpy")
    from mspcrosswalk.mappers import cloudradial

    return cloudradial


def test_cloudradial_company_and_endpoint(cr):
    from cloudradialpy.models import Company as CrCompany
    from cloudradialpy.models import Endpoint

    company = CrCompany.from_dict(
        {"companyId": 12, "name": "Acme", "psaKey": 42, "psaIdentifier": "ACME", "endpointCount": 3}
    )
    cref = cr.company_ref(company)
    assert cref.attributes == {"psa_id": "42", "psa_identifier": "ACME"}
    assert cref.record.raw["cloudradial"]["endpoint_count"] == 3

    endpoint = Endpoint.from_dict(
        {
            "companyEndpointId": 555,
            "companyId": 12,
            "name": "Reception PC",
            "machineName": "ACME-PC01",
            "serialNumber": "5CG1234",
            "manufacturer": "HP",
            "model": "EliteDesk 800",
            "os": "Windows 11 Pro",
            "osVersion": "23H2",
            "isServer": False,
            "isVirtual": False,
            "userName": "jsmith",
            "internalIp": "10.0.0.5",
            "externalIp": "203.0.113.5",
            "macAddress": "aa-bb-cc-dd-ee-01",
            "antiVirus": "Defender",
            "agentVersion": "3.1",
            "lastCheckIn": "2026-12-01T09:30:00Z",
        }
    )
    eref = cr.device_ref(endpoint)
    d = eref.record
    assert eref.attributes == {"company_id": "12"}
    assert d.hostname == "ACME-PC01" and d.device_type is DeviceType.WORKSTATION
    assert d.hardware.virtual is False
    assert d.os.version == "23H2" and d.network.external_ip == "203.0.113.5"
    assert d.agent.last_user == "jsmith"
    assert d.raw["cloudradial"]["anti_virus"] == "Defender"
    assert_round_trips(cref)
    assert_round_trips(eref)
    vm = cr.to_device(
        Endpoint.from_dict({"companyEndpointId": 1, "isServer": True, "isVirtual": True})
    )
    assert vm.device_type is DeviceType.VIRTUAL_MACHINE


# -- AvePoint --------------------------------------------------------------------------


def test_avepoint_customer():
    pytest.importorskip("avepointpy")
    from avepointpy.models import Customer, CustomerTenant

    from mspcrosswalk.mappers import avepoint

    customer = Customer(
        id="cust-1",
        organization="Acme Pty Ltd",
        owner_email="admin@acme.example",
        country_or_region="Australia",
        tenants=[CustomerTenant(id="t-1", name="acme.onmicrosoft.com"), CustomerTenant(id="t-2")],
    )
    ref = avepoint.company_ref(customer)
    assert ref.attributes == {"tenant_ids": ["t-1", "t-2"]}
    assert ref.record.name == "Acme Pty Ltd" and ref.record.address.country == "Australia"
    assert ref.record.raw["avepoint"]["tenants"][0]["name"] == "acme.onmicrosoft.com"
    assert_round_trips(ref)


# -- end to end ------------------------------------------------------------------------


def test_end_to_end_ncentral_threatlocker_cloudradial(nc, tl, cr):
    """Map three clients' models, link them, and look a device up across all three."""
    from cloudradialpy.models import Company as CrCompany
    from cloudradialpy.models import Endpoint
    from npycentral.models import Customer, Site
    from npycentral.models import Device as NcDevice
    from threatlockerpy.models import Computer, Organization

    cw = Crosswalk(
        matchers=[ExactIdMatcher("external_id", candidate_attr="psa_id"), *default_matchers()],
        fill_order=["cloudradial", "threatlocker", "itglue"],
    )
    cw.ingest(
        [
            nc.company_ref(
                Customer.from_dict(
                    {
                        "customerId": 100,
                        "customerName": "Acme Pty Ltd",
                        "orgUnitType": "CUSTOMER",
                        "parentId": 50,
                        "externalId": "42",
                    }
                )
            ),
            cr.company_ref(CrCompany.from_dict({"companyId": 12, "name": "ACME", "psaKey": 42})),
            tl.company_ref(Organization.parse({"organizationId": "o-1", "displayName": "Acme"})),
            nc.subunit_ref(
                Site.from_dict({"siteId": 501, "siteName": "Head office", "parentId": 100})
            ),
        ]
    )
    linked = cw.ingest(
        [
            nc.device_ref(NcDevice.from_dict(nc_device_payload())),
            cr.device_ref(
                Endpoint.from_dict(
                    {
                        "companyEndpointId": 555,
                        "companyId": 12,
                        "machineName": "ACME-PC01",
                        "serialNumber": "5CG1234",
                        "osVersion": "23H2",
                    }
                )
            ),
        ]
    )
    # N-central's list call has no serial (assets weren't loaded), so CloudRadial's
    # endpoint only gets a hostname suggestion, scoped to the same company.
    [first] = linked.needs_review
    assert (first.ref.platform, first.matcher, first.confidence) == ("cloudradial", "hostname", 0.8)
    cw.confirm(first)
    result = cw.ingest(
        [
            tl.device_ref(
                Computer.parse(
                    {
                        "computerId": "c-9",
                        "computerName": "acme-pc01",
                        "organizationId": "o-1",
                        "threatLockerVersion": "9.3.1",
                    }
                )
            )
        ]
    )
    # ThreatLocker has no serial: hostname plus company is only a suggestion.
    [suggestion] = result.needs_review
    assert suggestion.matcher == "hostname" and suggestion.confidence == 0.8
    cw.confirm(suggestion)
    cw.sync_relationships()

    d = cw.get_device(ncentral="1001")
    assert d.hostname == "acme-pc01" and d.source_of("hostname") == "ncentral"
    assert d.os.version == "23H2" and d.source_of("os.version") == "cloudradial"
    assert d.agent.agent_version == "9.3.1" and d.source_of("agent.agent_version") == "threatlocker"
    assert d.unlinked_platforms == ["itglue"]
    company = cw.get_company(cloudradial="12")
    assert d.company_id == company.entity_id
    assert d.subunit_id == cw.get_subunit(ncentral="501").entity_id
    assert [e.name for e in cw.subunits_of(company.entity_id)] == ["Head office"]
    assert cw.count_by(
        [cw.store.find("threatlocker", "c-9", "device").ref_for("threatlocker")], to="cloudradial"
    ) == {"12": 1}
    assert isinstance(d, Device)
    assert Device.from_json(d.to_json()) == d
