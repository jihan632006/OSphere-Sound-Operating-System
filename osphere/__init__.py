"""OSphere - a voice-controlled operating system layer for Ubuntu.

Stages map to the project report:
1. voice input            -> osphere.stt.recorder
2. speech-to-text         -> osphere.stt.whisper_engine
3. intent understanding   -> osphere.nlu
4. command processing     -> osphere.commands.registry
5. execution              -> osphere.executor
6. feedback               -> osphere.feedback
"""

from osphere.config import Config
from osphere.executor import CommandExecutor
from osphere.pipeline import OSpherePipeline

__version__ = "0.1.0"
__all__ = ["CommandExecutor", "Config", "OSpherePipeline", "__version__"]
