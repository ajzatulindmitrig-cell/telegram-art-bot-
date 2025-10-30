from fastapi import FastAPI, APIRouter, HTTPException, Request
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
import uuid
from datetime import datetime, timezone
from telegram import Bot, Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from emergentintegrations.llm.openai.image_generation import OpenAIImageGeneration
import asyncio

# Р°РіСЂСѓР·РєР° РїРµСЂРµРјРµРЅРЅС‹С… РѕРєСЂСѓР¶РµРЅРёСЏ
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# Р°СЃС‚СЂРѕР№РєР° Р»РѕРіРёСЂРѕРІР°РЅРёСЏ
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# РѕРґРєР»СЋС‡РµРЅРёРµ Рє MongoDB
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ.get('DB_NAME', 'telegram_image_bot')]

# Telegram Bot
telegram_token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
bot = None
if telegram_token:
    bot = Bot(token=telegram_token)

# OpenAI Image Generation С‡РµСЂРµР· Emergent
emergent_key = os.environ.get('EMERGENT_LLM_KEY', '')
image_generator = OpenAIImageGeneration(api_key=emergent_key) if emergent_key else None

# РЎРѕР·РґР°РЅРёРµ РїСЂРёР»РѕР¶РµРЅРёСЏ FastAPI
app = FastAPI()

# РѕСѓС‚РµСЂ СЃ РїСЂРµС„РёРєСЃРѕРј /api
api_router = APIRouter(prefix="/api")

# РЎС‚РёР»Рё РіРµРЅРµСЂР°С†РёРё
STYLES = {
    "СЂРµР°Р»РёСЃС‚РёС‡РЅС‹Р№": "photorealistic, high quality, realistic details, natural lighting",
    "РјСѓР»СЊС‚СЏС€РЅС‹Р№": "cartoon style, vibrant colors, animated character",
    "Р°РєРІР°СЂРµР»СЊ": "watercolor painting, soft colors, artistic brush strokes",
    "Р°РЅРёРјРµ": "anime style, manga art, japanese animation style",
    "С†РёС„СЂРѕРІРѕРµ РёСЃРєСѓСЃСЃС‚РІРѕ": "digital art, modern, vibrant, concept art",
    "РјР°СЃР»Рѕ": "oil painting, classical art style, rich textures",
    "РїРёРєСЃРµР»СЊР°СЂС‚": "pixel art, 8-bit style, retro gaming aesthetic"
}

# РѕРґРµР»Рё Pydantic
class ImageGeneration(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: int
    username: Optional[str] = None
    prompt: str
    style: str
    full_prompt: str
    image_url: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "pending"

# РҐСЂР°РЅРёР»РёС‰Рµ СЃРѕСЃС‚РѕСЏРЅРёР№ РїРѕР»СЊР·РѕРІР°С‚РµР»РµР№ (РІ РїР°РјСЏС‚Рё)
user_states = {}

@api_router.get("/")
async def root():
    return {"message": "Telegram Image Bot API"}

@api_router.post("/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    if secret != os.environ.get('WEBHOOK_SECRET', 'telegram_bot_secret_key_12345'):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    if not bot:
        raise HTTPException(status_code=500, detail="Bot not configured")
    try:
        update_data = await request.json()
        update = Update.de_json(update_data, bot)
        if update.message:
            await handle_message(update.message)
        elif update.callback_query:
            await handle_callback_query(update.callback_query)
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Webhook error: {str(e)}")
        raise HTTPException(status_code=500, detail="Processing failed")

async def handle_message(message):
    chat_id = message.chat_id
    text = message.text.lower().strip() if message.text else ""
    username = message.from_user.username

    if username:
        await db.users.update_one({"user_id": chat_id}, {"": {"username": username}}, upsert=True)

    if text.startswith('/start'):
        welcome_text = (
            "?? *СЂРёРІРµС‚! РЇ Р±РѕС‚ РґР»СЏ СЃРѕР·РґР°РЅРёСЏ РёР·РѕР±СЂР°Р¶РµРЅРёР№*\n\n"
            "РЇ РјРѕРіСѓ СЃРѕР·РґР°С‚СЊ Р»СЋР±РѕРµ РёР·РѕР±СЂР°Р¶РµРЅРёРµ РїРѕ РІР°С€РµРјСѓ РѕРїРёСЃР°РЅРёСЋ!\n\n"
            "*Р°Рє РёСЃРїРѕР»СЊР·РѕРІР°С‚СЊ:*\n"
            "1. Р°РїРёС€РёС‚Рµ С‚РµРєСЃС‚РѕРІРѕРµ РѕРїРёСЃР°РЅРёРµ РёР·РѕР±СЂР°Р¶РµРЅРёСЏ\n"
            "2. С‹Р±РµСЂРёС‚Рµ СЃС‚РёР»СЊ РёР· РїСЂРµРґР»РѕР¶РµРЅРЅС‹С…\n"
            "3. РѕР»СѓС‡РёС‚Рµ РіРѕС‚РѕРІРѕРµ РёР·РѕР±СЂР°Р¶РµРЅРёРµ!\n\n"
            "*РѕСЃС‚СѓРїРЅС‹Рµ РєРѕРјР°РЅРґС‹:*\n"
            "/start - РѕРєР°Р·Р°С‚СЊ СЌС‚Рѕ СЃРѕРѕР±С‰РµРЅРёРµ\n"
            "/history - РѕСЃРјРѕС‚СЂРµС‚СЊ РёСЃС‚РѕСЂРёСЋ РІР°С€РёС… РёР·РѕР±СЂР°Р¶РµРЅРёР№\n"
            "/styles - РЎРїРёСЃРѕРє РґРѕСЃС‚СѓРїРЅС‹С… СЃС‚РёР»РµР№"
        )
        await bot.send_message(chat_id=chat_id, text=welcome_text, parse_mode=ParseMode.MARKDOWN_V2)
    elif text.startswith('/history'):
        history = await db.image_generations.find({"user_id": chat_id, "status": "completed"}).sort("timestamp", -1).limit(5).to_list(5)
        if not history:
            await bot.send_message(chat_id=chat_id, text="??  РІР°СЃ РїРѕРєР° РЅРµС‚ СЃРѕР·РґР°РЅРЅС‹С… РёР·РѕР±СЂР°Р¶РµРЅРёР№. С‚РїСЂР°РІСЊС‚Рµ РѕРїРёСЃР°РЅРёРµ, С‡С‚РѕР±С‹ СЃРѕР·РґР°С‚СЊ РїРµСЂРІРѕРµ!")
        else:
            for item in history:
                caption = f"?? {item['prompt']}\n?? РЎС‚РёР»СЊ: {item['style']}"
                await bot.send_photo(chat_id=chat_id, photo=item['image_url'], caption=caption)
    elif text.startswith('/styles'):
        styles_list = "\n".join([f"вЂў *{name.capitalize()}*: {desc.split(',')[0]}" for name, desc in STYLES.items()])
        styles_text = f"*РѕСЃС‚СѓРїРЅС‹Рµ СЃС‚РёР»Рё:*\n\n{styles_list}"
        await bot.send_message(chat_id=chat_id, text=styles_text, parse_mode=ParseMode.MARKDOWN_V2)
    else:
        user_states[chat_id] = {"prompt": text}
        keyboard = []
        for style in STYLES.keys():
            keyboard.append([InlineKeyboardButton(style.capitalize(), callback_data=f"style_{style}")])
        reply_markup = InlineKeyboardMarkup(keyboard)
        await bot.send_message(chat_id=chat_id, text="?? С‚Р»РёС‡РЅРѕ! РўРµРїРµСЂСЊ РІС‹Р±РµСЂРёС‚Рµ СЃС‚РёР»СЊ РґР»СЏ РёР·РѕР±СЂР°Р¶РµРЅРёСЏ:", reply_markup=reply_markup)

async def handle_callback_query(callback_query):
    chat_id = callback_query.message.chat_id
    data = callback_query.data

    if data.startswith('style_'):
        style = data.replace('style_', '')
        if chat_id not in user_states:
            await bot.answer_callback_query(callback_query.id, text="РЎРЅР°С‡Р°Р»Р° РѕС‚РїСЂР°РІСЊС‚Рµ РѕРїРёСЃР°РЅРёРµ РёР·РѕР±СЂР°Р¶РµРЅРёСЏ.")
            return

        user_data = user_states[chat_id]
        prompt = user_data["prompt"]

        style_prompt = STYLES.get(style, "")
        full_prompt = f"{prompt}, {style_prompt}, high quality, detailed"

        await bot.answer_callback_query(callback_query.id, text=f"? РЎС‚РёР»СЊ: {style}")
        status_message = await bot.send_message(chat_id=chat_id, text="? РµРЅРµСЂРёСЂСѓСЋ РёР·РѕР±СЂР°Р¶РµРЅРёРµ... С‚Рѕ РјРѕР¶РµС‚ Р·Р°РЅСЏС‚СЊ РґРѕ РјРёРЅСѓС‚С‹.")

        try:
            images = await image_generator.generate_images(prompt=full_prompt, model="gpt-image-1", number_of_images=1)
            image_url = images[0] if images else None

            if image_url:
                generation_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": chat_id,
                    "username": user_data.get("username"),
                    "prompt": prompt,
                    "style": style,
                    "full_prompt": full_prompt,
                    "image_url": image_url,
                    "timestamp": datetime.now(timezone.utc),
                    "status": "completed"
                }
                await db.image_generations.insert_one(generation_doc)

                caption = f"? Р°С€Рµ РёР·РѕР±СЂР°Р¶РµРЅРёРµ РіРѕС‚РѕРІРѕ!\n\n?? РїРёСЃР°РЅРёРµ: {prompt}\n?? РЎС‚РёР»СЊ: {style}"
                await bot.send_photo(chat_id=chat_id, photo=image_url, caption=caption)

                await bot.delete_message(chat_id=chat_id, message_id=status_message.message_id)
            else:
                raise Exception("No image generated")

        except Exception as e:
            logger.error(f"Image generation error: {str(e)}")
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_message.message_id,
                text=f"? С€РёР±РєР° РїСЂРё РіРµРЅРµСЂР°С†РёРё РёР·РѕР±СЂР°Р¶РµРЅРёСЏ: {str(e)}\nРѕРїСЂРѕР±СѓР№С‚Рµ РµС‰С‘ СЂР°Р·."
            )
            if 'generation_doc' in locals():
                await db.image_generations.update_one({"id": generation_doc.get("id")}, {"": {"status": "failed"}})
        finally:
            if chat_id in user_states:
                del user_states[chat_id]

# РєР»СЋС‡Р°РµРј СЂРѕСѓС‚РµСЂ
app.include_router(api_router)

# Middleware CORS
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
