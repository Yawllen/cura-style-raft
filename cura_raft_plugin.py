# /// script
# requires-python = ">=3.12"
# [tool.orcaslicer.plugin]
# name = "Cura-style raft"
# description = "Generate a raft using CuraEngine 5.13.0"
# author = "Cura-style raft contributors"
# version = "0.1.0a8"
# type = "slicing-pipeline"
# ///
import orca
from cura_style_raft.orca_plugin import CuraRaft


@orca.plugin
class CuraRaftPackage(orca.base):
    def register_capabilities(self):
        context = getattr(orca.slicing, "SlicingPipelineContext", None)
        print_object = getattr(getattr(orca, "host", None), "PrintObject", None)
        if (getattr(context, "external_raft_api", 0) < 3 or
                not hasattr(getattr(orca.slicing, "Step", None), "psPrepareRaft") or
                not hasattr(getattr(orca.slicing, "Step", None), "psFinalizeRaft") or
                not hasattr(context, "install_raft") or not hasattr(print_object, "mesh")):
            raise RuntimeError("Cura-style raft 0.1.0a8 requires the matching OrcaSlicer Cura Raft build")
        orca.register_capability(CuraRaft)
