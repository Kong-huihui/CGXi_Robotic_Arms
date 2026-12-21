"""GR00T N1.7 modality config for the CGXi right-arm simulator."""
from gr00t.configs.data.embodiment_configs import register_modality_config
from gr00t.data.embodiment_tags import EmbodimentTag
from gr00t.data.types import (
    ActionConfig, ActionFormat, ActionRepresentation, ActionType, ModalityConfig,
)

groups = ["single_arm", "gripper"]
c6_config = {
    "video": ModalityConfig(delta_indices=[0], modality_keys=["overhead", "right_wrist"]),
    "language": ModalityConfig(delta_indices=[0], modality_keys=["annotation.human.task_description"]),
    "state": ModalityConfig(delta_indices=[0], modality_keys=groups),
    "action": ModalityConfig(
        delta_indices=list(range(16)), modality_keys=groups,
        action_configs=[
            ActionConfig(rep=rep, type=ActionType.NON_EEF, format=ActionFormat.DEFAULT)
            for rep in (ActionRepresentation.RELATIVE, ActionRepresentation.ABSOLUTE)
        ],
    ),
}
register_modality_config(c6_config, embodiment_tag=EmbodimentTag.NEW_EMBODIMENT)
