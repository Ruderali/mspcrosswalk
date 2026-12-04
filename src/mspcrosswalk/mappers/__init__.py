"""Optional mappers from platform clients' own models to archetypes.

Each module maps one client library's typed models (never raw API JSON) and needs that
client installed, through its extra:

==========================================  =================================  ==============
Module                                      Client                             Extra
==========================================  =================================  ==============
:mod:`mspcrosswalk.mappers.ncentral`        ``npycentral``                     ``ncentral``
:mod:`mspcrosswalk.mappers.cwmanage`        ``ConnectPyse-Manage``             ``cwmanage``
:mod:`mspcrosswalk.mappers.threatlocker`    ``threatlockerpy``                 ``threatlocker``
:mod:`mspcrosswalk.mappers.cloudradial`     ``cloudradialpy``                  ``cloudradial``
:mod:`mspcrosswalk.mappers.avepoint`        ``avepointpy``                     ``avepoint``
==========================================  =================================  ==============

Every module exposes the same shape: ``PLATFORM`` (the default platform name), then
``to_<archetype>(obj)`` returning the archetype and ``<archetype>_ref(obj)`` returning a
:class:`~mspcrosswalk.PlatformRef` carrying it, ready for ``Crosswalk.ingest``. Pass
``platform=`` to name the platform differently (two N-central servers, say).

Mappers fill only what the client's list call reliably provides, put the platform's own
IDs for related things in ``ref.attributes`` (``company_id``, ``subunit_id``, ...), and
keep every field they didn't map in the record's raw tail.
"""
