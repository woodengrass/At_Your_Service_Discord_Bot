import io
import logging

import discord

from core.i18n import i18n

logger = logging.getLogger(__name__)

TRANSCRIPT_MESSAGE_LIMIT = 5000
TRANSCRIPT_FILE_MAX_BYTES = 7_500_000


async def export_ticket_transcript(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)

    file_buffers: list[io.BytesIO] = []
    transcript_lines: list[bytes] = []
    exported_count = 0
    try:
        async for message in interaction.channel.history(limit=TRANSCRIPT_MESSAGE_LIMIT):
            if not message.content:
                continue
            timestamp = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
            line = f"[{timestamp}] {message.author.name}: {message.content}\n".encode("utf-8")
            transcript_lines.append(line)
            exported_count += 1
            if exported_count % 500 == 0:
                await interaction.edit_original_response(
                    content=i18n.get_text(
                        "messages.export_progress", interaction.guild.id, count=exported_count
                    )
                )

        if not transcript_lines:
            await interaction.edit_original_response(
                content=i18n.get_text("messages.ticket_transcript_empty", interaction.guild.id)
            )
            return

        current_buffer = io.BytesIO()
        for line in reversed(transcript_lines):
            if current_buffer.tell() and current_buffer.tell() + len(line) > TRANSCRIPT_FILE_MAX_BYTES:
                current_buffer.seek(0)
                file_buffers.append(current_buffer)
                current_buffer = io.BytesIO()
            current_buffer.write(line)
        current_buffer.seek(0)
        file_buffers.append(current_buffer)

        files = [
            discord.File(
                file_buffer,
                filename=f"transcript-{interaction.channel.name}-{index}.txt",
            )
            for index, file_buffer in enumerate(file_buffers, start=1)
        ]
        transcript_message = i18n.get_text("messages.ticket_transcript", interaction.guild.id)
        await interaction.followup.send(content=transcript_message, files=files, ephemeral=True)
        await interaction.edit_original_response(content=transcript_message)
    except Exception as error:
        logger.error(f"匯出客服單聊天紀錄失敗：{error}", exc_info=True)
        await interaction.edit_original_response(
            content=i18n.get_text("messages.ticket_transcript_failed", interaction.guild.id)
        )
