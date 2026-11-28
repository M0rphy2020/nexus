"""Example NEXUS plugin: a storage-capability diagnostic registration.

This file demonstrates the complete plugin contract from the outside: a module
that exposes a valid `manifest` and a `register(context)` function. Real
plugins ship as separate packages and are discovered via the
``nexus.plugins`` entry-point group; NEXUS never imports plugin code until
the operator asks for it.
"""

from nexus.plugins.api import PluginContext, PluginManifest

manifest = PluginManifest(
    name="disk-quoter",
    version="1.0.0",
    description="Example plugin registering a storage capacity diagnostic.",
    capabilities=("diagnostic",),
)


def register(context: PluginContext) -> None:
    context.registry.add(
        "diagnostic",
        "disk-quoter/capacity-note",
        {"kind": "capacity", "message": "Track storage growth alongside NEXUS forecasts."},
    )