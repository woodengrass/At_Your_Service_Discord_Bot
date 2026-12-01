import discord

from core.i18n import i18n

HUMAN_CHECK_CUSTOM_ID = "verify:human_check"


class VerificationButtonView(discord.ui.View):
    """貼在驗證頻道的「我是人類」持久化按鈕。"""

    def __init__(self, guild_id: int = 0) -> None:
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(
            style=discord.ButtonStyle.success,
            label=i18n.get_text("ui.human_check", guild_id),
            custom_id=HUMAN_CHECK_CUSTOM_ID
        ))
