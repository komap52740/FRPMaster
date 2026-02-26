import aiofiles
import aiohttp
import shutil
from pathlib import Path
from app.core.config import settings

BASE_DIR = Path(__file__).resolve().parent.parent.parent
STORAGE_DIR = BASE_DIR / "storage"
ORDERS_DIR = STORAGE_DIR / "orders"

def get_order_folder(order_id: int) -> Path:
    folder = ORDERS_DIR / str(order_id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def get_items_folder(order_id: int) -> Path:
    folder = get_order_folder(order_id) / "items"
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def get_payment_folder(order_id: int) -> Path:
    folder = get_order_folder(order_id) / "payment"
    folder.mkdir(parents=True, exist_ok=True)
    return folder

async def delete_order_folder(order_id: int):
    folder = ORDERS_DIR / str(order_id)
    if folder.exists():
        shutil.rmtree(folder)

async def download_photo(bot, file_id: str, destination: Path):
    file = await bot.get_file(file_id)
    url = f"https://api.telegram.org/file/bot{bot.token}/{file.file_path}"
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            async with aiofiles.open(destination, 'wb') as f:
                async for chunk in resp.content.iter_chunked(8192):
                    await f.write(chunk)