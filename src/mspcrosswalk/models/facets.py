"""Facets: small optional parts an archetype is composed from.

A facet groups fields that only some platforms (or only some kinds of thing) report. A
firewall can carry both ``network`` and ``firmware``; a laptop ``hardware``, ``os`` and
``agent``. Every field inside a facet is nullable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from mspcrosswalk.models._serial import Model


class Facet(Model):
    """Marker base for facets."""


@dataclass
class Hardware(Facet):
    """Physical or virtual hardware."""

    TYPE = "hardware"

    manufacturer: Optional[str] = None
    model: Optional[str] = None
    cpu: Optional[str] = None
    ram_bytes: Optional[int] = None
    warranty_expiry: Optional[date] = None
    virtual: Optional[bool] = None


@dataclass
class OperatingSystem(Facet):
    """The operating system a device reports."""

    TYPE = "operating_system"

    name: Optional[str] = None
    version: Optional[str] = None
    build: Optional[str] = None
    edition: Optional[str] = None
    architecture: Optional[str] = None


@dataclass
class NetworkInterfaces(Facet):
    """Addresses a device reports. MAC addresses are normalised to ``aa:bb:cc:dd:ee:ff``."""

    TYPE = "network_interfaces"

    ip_addresses: Optional[list[str]] = None
    mac_addresses: Optional[list[str]] = None
    external_ip: Optional[str] = None
    domain: Optional[str] = None


@dataclass
class Agent(Facet):
    """The monitoring or security agent that reports the device."""

    TYPE = "agent"

    agent_version: Optional[str] = None
    online: Optional[bool] = None
    last_user: Optional[str] = None


@dataclass
class Firmware(Facet):
    """Firmware, mostly for network gear."""

    TYPE = "firmware"

    version: Optional[str] = None


@dataclass
class Address(Facet):
    """A postal address."""

    TYPE = "address"

    street1: Optional[str] = None
    street2: Optional[str] = None
    city: Optional[str] = None
    region: Optional[str] = None
    postal_code: Optional[str] = None
    country: Optional[str] = None


__all__ = [
    "Address",
    "Agent",
    "Facet",
    "Firmware",
    "Hardware",
    "NetworkInterfaces",
    "OperatingSystem",
]
