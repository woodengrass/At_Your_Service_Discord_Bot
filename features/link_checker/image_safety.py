import logging
import warnings

import discord
import imagehash
from PIL import Image
from pyzbar.pyzbar import decode as decode_qr_codes

from core.config import CONFIG
from features.link_checker.service import ScamHashes

logger = logging.getLogger(__name__)

IMAGE_FILE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
SCAM_IMAGE_HAMMING_THRESHOLD = 8  # 感知雜湊漢明距離門檻，數值越小代表要求越接近原圖

IMAGE_MAX_PIXELS = CONFIG.get("link_checker", {}).get("image_max_pixels", 40_000_000)
# Pillow 在讀取圖片標頭時即套用像素硬上限，避免進入完整解碼流程。
Image.MAX_IMAGE_PIXELS = IMAGE_MAX_PIXELS


def is_image_attachment(attachment: discord.Attachment) -> bool:
    """
    判斷附件是否為圖片檔案。

    Args:
        attachment: Discord 附件物件

    Returns:
        True 表示是圖片
    """
    if attachment.content_type and attachment.content_type.startswith("image/"):
        return True
    return attachment.filename.lower().endswith(IMAGE_FILE_EXTENSIONS)


def process_image(
    image_filename: str, check_qr: bool, scam_hashes: ScamHashes, *, max_pixels: int
) -> tuple[list[str], str | None]:
    """
    同步處理單張圖片：解碼 QR code 取得網址、計算感知雜湊並比對已知詐騙圖片。
    內含 CPU-bound 運算（QR 解碼、雜湊計算），呼叫端應以 asyncio.to_thread 執行，避免阻塞事件迴圈。

    Args:
        image_filename: 圖片暫存檔完整路徑
        check_qr: 是否解碼 QR code
        scam_hashes: 要比對的詐騙圖片感知雜湊

    Returns:
        (QR code 中解出的網址清單, 相符的詐騙圖片標籤；沒有相符則為 None)
    """
    qr_urls: list[str] = []
    matched_label: str | None = None

    if not check_qr and not scam_hashes:
        return qr_urls, matched_label

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(image_filename) as image:
                if image.width * image.height > max_pixels:
                    logger.warning("圖片像素超過上限：%s", image_filename)
                    return qr_urls, matched_label

                if check_qr:
                    try:
                        for qr_code in decode_qr_codes(image):
                            try:
                                qr_urls.append(qr_code.data.decode("utf-8"))
                            except UnicodeDecodeError:
                                continue
                    except Exception as error:
                        logger.error(f"QR code 解碼失敗：{error}", exc_info=True)

                if scam_hashes:
                    try:
                        current_hash = imagehash.phash(image)
                        for scam_hash_hex, label in scam_hashes:
                            scam_hash = imagehash.hex_to_hash(scam_hash_hex)
                            if current_hash - scam_hash <= SCAM_IMAGE_HAMMING_THRESHOLD:
                                matched_label = label
                                break
                    except Exception as error:
                        logger.error(f"圖片感知雜湊比對失敗：{error}", exc_info=True)
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        logger.warning("拒絕像素超過上限的圖片：%s", image_filename)
    except Exception as error:
        logger.error(f"開啟圖片附件失敗：{error}", exc_info=True)

    return qr_urls, matched_label
