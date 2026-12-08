"""The two tools that give an agent its skills."""

from agentforge.events import Event, EventKind
from agentforge.skills.skill import SkillSet, render_loaded
from agentforge.tools import FunctionTool, ToolContext, tool


def make_skill_tools(skills: SkillSet) -> list[FunctionTool]:
    @tool
    async def load_skill(name: str, ctx: ToolContext) -> str:
        """Load a skill's full instructions. Call this BEFORE doing work that a skill covers.

        Args:
            name: The skill name, exactly as listed under Available skills.
        """
        skill = skills.get(name)
        content = skill.load()
        ctx.emit(
            Event(
                author=ctx.agent_name,
                kind=EventKind.SKILL_LOADED,
                data={
                    "skill": skill.name,
                    "version": content.version,
                    "sha256": content.sha256,  # of the SKILL.md that was served
                    "digest": skill.digest,  # of the whole folder when the agent started
                    "bytes": content.size,
                },
            )
        )
        return render_loaded(content)

    @tool
    async def read_skill_file(skill: str, path: str, ctx: ToolContext) -> str:
        """Read a reference file that belongs to a skill, as named in the skill's instructions.

        Args:
            skill: The skill name.
            path: File path relative to the skill folder, e.g. references/matrix.md.
        """
        found = skills.get(skill)
        file = found.read_file(path, max_bytes=skills.max_file_bytes)
        ctx.emit(
            Event(
                author=ctx.agent_name,
                kind=EventKind.SKILL_FILE_READ,
                data={"skill": found.name, "path": file.path, "sha256": file.sha256, "bytes": file.size},
            )
        )
        return file.text

    return [load_skill, read_skill_file]
