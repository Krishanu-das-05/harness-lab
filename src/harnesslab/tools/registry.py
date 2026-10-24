"""All tools by name. A task's toolset selects from these."""

from harnesslab.tools.base import ToolSpec
from harnesslab.tools.exec import EXEC_TOOLS
from harnesslab.tools.fs import FS_TOOLS

ALL_TOOLS: dict[str, ToolSpec] = {t.name: t for t in [*FS_TOOLS, *EXEC_TOOLS]}
