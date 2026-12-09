#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
================================================================================
RADUALPH HOST & ENTERPRISE CLOUD TERMINAL (v20.0 Ultimate Production Edition)
================================================================================
Author / Brand: Radualph / Lolita Cloud Enterprise (@maxxproduction)
Description:
    Enterprise Telegram Bot Hosting Platform & Remote Terminal.
    - FIXED: All callback buttons instantly acknowledge with `bot.answer_callback_query()` 
      at the very beginning so buttons never spin or freeze.
    - Robust Markdown escaping on all dynamic notifications and approval messages.
    - Pre-configured with:
        * Bot Token: 8738739768:AAHXCnbQv4zQ3WF-S-xRygORMCRakyOBgDY
        * Admin ID: 5471083342
        * Payout / Review Channel: -1004437555777
        * Mandatory Force-Join Main Channel: @maxxproduction (https://t.me/maxxproduction)
================================================================================
"""

import telebot
from telebot import types
import subprocess
import os
import sys
import psutil
import json
import time
import threading
import traceback
import logging
import shutil
import urllib.parse
import zipfile
import tarfile
from datetime import datetime, timedelta

# ------------------------------------------------------------------------------
# 1. LOGGING & INITIALIZATION
# ------------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("RadualphEnterpriseHost")

BOT_TOKEN = os.getenv("BOT_TOKEN", "8738739768:AAHXCnbQv4zQ3WF-S-xRygORMCRakyOBgDY")
OWNER_ID_ENV = os.getenv("OWNER_ID", "5471083342")
PAYOUT_CHANNEL_ENV = os.getenv("PAYOUT_CHANNEL_ID", "-1004437555777")
MAIN_CHANNEL_USERNAME = os.getenv("MAIN_CHANNEL", "@maxxproduction")

if not BOT_TOKEN:
    sys.exit("[CRITICAL ERROR] 'BOT_TOKEN' environment variable is missing!")

try:
    OWNER_ID = int(OWNER_ID_ENV)
    PAYOUT_CHANNEL_ID = int(PAYOUT_CHANNEL_ENV)
except ValueError:
    sys.exit("[CRITICAL ERROR] 'OWNER_ID' and 'PAYOUT_CHANNEL_ID' must be valid integers!")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)

# ------------------------------------------------------------------------------
# 2. CONSTANTS & STORAGE PATHS
# ------------------------------------------------------------------------------
USERS_FILE = "allowed_users.json"
CONFIG_FILE = "bot_config.json"
MAX_CHANNELS = 10

BASE_WORK_DIR = os.path.abspath("users_data")
os.makedirs(BASE_WORK_DIR, exist_ok=True)

active_bots = {}                    # {bot_id: {'id': id, 'user_id': uid, 'name': name, 'cmd': cmd, 'process': proc, 'dir': path, 'log_path': path, 'started_at': ts}}
pending_deployments = {}            # {dep_id: {'user_id': uid, 'chat_id': cid, 'username': uname, 'first_name': fname, 'type': 'file'|'git', 'file_path': path, 'file_id': fid, 'repo_url': url, 'proj_name': pname}}
waiting_for_channel_forward = set() # owner IDs waiting for channel forward
START_TIME = time.time()

# ------------------------------------------------------------------------------
# 3. HELPERS & SANITIZATION
# ------------------------------------------------------------------------------

def escape_markdown(text: str) -> str:
    if not text:
        return ""
    for ch in ['*', '_', '`', '[', ']']:
        text = text.replace(ch, f"\\{ch}")
    return str(text)

def load_users() -> dict:
    default_data = {str(OWNER_ID): None}
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    migrated = {str(uid): None for uid in data}
                    migrated[str(OWNER_ID)] = None
                    save_users(migrated)
                    return migrated
                elif isinstance(data, dict):
                    data[str(OWNER_ID)] = None
                    return data
        except Exception as e:
            logger.error(f"Error loading users: {e}")
    return default_data

def save_users(users_dict: dict) -> None:
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(users_dict, f, indent=4)
    except Exception as e:
        logger.error(f"Error saving users: {e}")

def get_default_main_channel_entry() -> dict:
    clean_uname = MAIN_CHANNEL_USERNAME.lstrip("@")
    return {
        "id": f"@{clean_uname}",
        "title": f"Main Channel (@{clean_uname})",
        "username": clean_uname,
        "invite_link": f"https://t.me/{clean_uname}"
    }

def load_config() -> dict:
    default_ch = get_default_main_channel_entry()
    default_config = {
        "required_channels": [default_ch],
        "payout_channel": PAYOUT_CHANNEL_ID
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "required_channels" not in data or not isinstance(data["required_channels"], list):
                    data["required_channels"] = [default_ch]
                else:
                    clean_uname = MAIN_CHANNEL_USERNAME.lstrip("@").lower()
                    has_main = any(
                        str(c.get("username", "")).lower() == clean_uname or
                        str(c.get("id", "")).lstrip("@").lower() == clean_uname
                        for c in data["required_channels"]
                    )
                    if not has_main:
                        data["required_channels"].insert(0, default_ch)
                if "payout_channel" not in data:
                    data["payout_channel"] = PAYOUT_CHANNEL_ID
                save_config(data)
                return data
        except Exception as e:
            logger.error(f"Error loading config: {e}")
    save_config(default_config)
    return default_config

def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=4)
    except Exception as e:
        logger.error(f"Error saving config: {e}")

allowed_users = load_users()
bot_config = load_config()

def get_payout_channel() -> int:
    return int(bot_config.get("payout_channel", PAYOUT_CHANNEL_ID))

def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID

def is_allowed_user(user_id: int) -> bool:
    if is_owner(user_id):
        return True
    uid_str = str(user_id)
    if uid_str not in allowed_users:
        return False
    expiry = allowed_users[uid_str]
    if expiry is None:
        return True
    if time.time() < float(expiry):
        return True
    return False

def get_user_expiry_text(user_id: int) -> str:
    if is_owner(user_id):
        return "Unlimited (Owner)"
    uid_str = str(user_id)
    if uid_str not in allowed_users:
        return "Not Authorized"
    expiry = allowed_users[uid_str]
    if expiry is None:
        return "Lifetime (Unlimited)"
    rem = float(expiry) - time.time()
    if rem <= 0:
        return "Expired"
    days = int(rem // 86400)
    hours = int((rem % 86400) // 3600)
    mins = int((rem % 3600) // 60)
    dt_str = datetime.fromtimestamp(float(expiry)).strftime("%Y-%m-%d %H:%M")
    return f"{days}d {hours}h {mins}m left (Until {dt_str})"

def stop_and_cleanup_user_bots(target_user_id: int) -> int:
    to_remove = [bid for bid, b in active_bots.items() if b['user_id'] == target_user_id]
    for bid in to_remove:
        b = active_bots[bid]
        try:
            b['process'].terminate()
        except Exception:
            pass
        shutil.rmtree(b['dir'], ignore_errors=True)
        del active_bots[bid]
    return len(to_remove)

def get_user_workspace(user_id: int) -> str:
    ud = os.path.join(BASE_WORK_DIR, str(user_id))
    os.makedirs(ud, exist_ok=True)
    return ud

def check_channel_subscriptions(user_id: int) -> tuple[bool, list]:
    if is_owner(user_id):
        return True, []
    channels = bot_config.get("required_channels", [])
    if not channels:
        return True, []

    missing = []
    for ch in channels:
        ch_id = ch.get("id")
        try:
            member = bot.get_chat_member(ch_id, user_id)
            if member.status not in ['member', 'administrator', 'creator']:
                missing.append(ch)
        except Exception as e:
            logger.warning(f"Subscription check error for {user_id} on {ch_id}: {e}")
            missing.append(ch)
    return (len(missing) == 0), missing

def get_join_channels_keyboard(missing_channels: list) -> types.InlineKeyboardMarkup:
    markup = types.InlineKeyboardMarkup(row_width=1)
    for i, ch in enumerate(missing_channels, 1):
        link = ch.get("invite_link")
        title = ch.get("title", f"Channel {i}")
        if link:
            markup.add(types.InlineKeyboardButton(f"📢 Join {title}", url=link))
    markup.add(types.InlineKeyboardButton("🔄 Verify Membership", callback_data="verify_membership"))
    return markup

def get_uptime() -> str:
    s = int(time.time() - START_TIME)
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    return f"{d}d {h}h {m}m {sec}s"

# ------------------------------------------------------------------------------
# 4. BACKGROUND EXPIRATION WATCHER THREAD
# ------------------------------------------------------------------------------

def expiration_watcher_loop():
    while True:
        try:
            now = time.time()
            expired_uids = []
            for uid_str, expiry in list(allowed_users.items()):
                if int(uid_str) == OWNER_ID:
                    continue
                if expiry is not None and now >= float(expiry):
                    expired_uids.append(int(uid_str))

            for uid in expired_uids:
                logger.info(f"Access expired for user {uid}. Revoking access and unhosting bots...")
                allowed_users.pop(str(uid), None)
                save_users(allowed_users)
                removed_count = stop_and_cleanup_user_bots(uid)

                try:
                    bot.send_message(
                        uid,
                        f"⏳ *[SUBSCRIPTION EXPIRED]*\n\n"
                        f"Your hosting access duration has ended.\n"
                        f"▪️ Access Status: `REVOKED`\n"
                        f"▪️ Unhosted Bots: `{removed_count}`\n\n"
                        f"Type /start to request a renewal from the Admin.",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass

                try:
                    bot.send_message(
                        OWNER_ID,
                        f"🔔 *[USER PLAN EXPIRED]*\n"
                        f"👤 User ID: `{uid}`\n"
                        f"🛑 Unhosted Bots: `{removed_count}`\n"
                        f"🔒 Access automatically removed.",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Expiration watcher error: {e}")

        time.sleep(30)

# ------------------------------------------------------------------------------
# 5. UI MENUS
# ------------------------------------------------------------------------------

def get_main_menu_keyboard(user_id: int) -> types.InlineKeyboardMarkup:
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🤖 My Deployed Bots", callback_data="view_my_bots_list"),
        types.InlineKeyboardButton("📤 Deploy New Project", callback_data="btn_deploy_wizard")
    )
    markup.add(
        types.InlineKeyboardButton("⏳ Server & Plan Status", callback_data="btn_status"),
        types.InlineKeyboardButton("🪪 My User ID", callback_data="btn_myid")
    )
    if is_owner(user_id):
        markup.add(
            types.InlineKeyboardButton("👑 Admin Control Panel", callback_data="btn_admin_panel"),
            types.InlineKeyboardButton("📢 Channel Manager", callback_data="btn_channel_info")
        )
    markup.add(types.InlineKeyboardButton("📖 Help & Guide", callback_data="btn_help"))
    return markup

def get_back_keyboard() -> types.InlineKeyboardMarkup:
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔙 Back to Main Menu", callback_data="btn_main_menu"))
    return markup

def get_help_text(user_id: int) -> str:
    count = len(bot_config.get("required_channels", []))
    plan_status = get_user_expiry_text(user_id)
    return (
        "👑 *RADUALPH HOST & CLOUD TERMINAL* 👑\n"
        "═════════════════════════════════════════\n"
        "Welcome to your secure hosting dashboard! 🚀\n\n"
        f"🎟 *Your Plan Status:* `{plan_status}`\n"
        f"📢 *Official Channel:* `{escape_markdown(MAIN_CHANNEL_USERNAME)}`\n\n"
        "🔒 *DEPLOYMENT & APPROVAL WORKFLOW:*\n"
        "▪️ Upload your project (`.zip`, `.tar`, `.py`, `.js`, or GitHub link).\n"
        "▪️ Your submission is sent to the **Admin Payout/Review Channel**.\n"
        "▪️ Once approved by the Admin, your bot launches automatically!\n\n"
        "⚙️ *MANAGEMENT COMMANDS:*\n"
        "▪️ `/deploy` - Deploy a bot project 🚀\n"
        "▪️ `/bots` - Manage your deployed bots 🤖\n"
        "▪️ `/status` - Server vitals & plan expiry ⏳\n"
        "▪️ `/menu` - Open main dashboard 🎛\n\n"
        f"🔒 *Required Channels:* `{count} / {MAX_CHANNELS}`\n"
        "═════════════════════════════════════════\n"
        "*SYSTEM READY >_* Choose an option below:"
    )

# ------------------------------------------------------------------------------
# 6. START & AUTH HANDLERS
# ------------------------------------------------------------------------------

@bot.message_handler(commands=['start', 'help', 'menu'])
def send_menu(message):
    user_id = message.from_user.id
    if is_owner(user_id):
        bot.reply_to(message, get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
        return

    is_all_joined, missing = check_channel_subscriptions(user_id)
    if not is_all_joined:
        bot.reply_to(
            message,
            f"⚠️ *[MEMBERSHIP REQUIRED]*\n\n"
            f"You must join our main channel ({escape_markdown(MAIN_CHANNEL_USERNAME)}) and all required channels below to use this bot:",
            parse_mode="Markdown",
            reply_markup=get_join_channels_keyboard(missing)
        )
        return

    if not is_allowed_user(user_id):
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("📩 Request Admin Approval", callback_data="send_auth_request"))
        bot.reply_to(
            message,
            "✅ *[CHANNELS VERIFIED]*\nYou are subscribed to all required channels.\n\n"
            "🔒 *[AUTHORIZATION REQUIRED]*\nYour account is not active or your plan has expired.\n"
            "Click below to request timed access (1 Day / 7 Days / 20 Days) from the Admin:",
            parse_mode="Markdown",
            reply_markup=markup
        )
        return

    bot.reply_to(message, get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))

@bot.message_handler(commands=['myid'])
def my_id_cmd(message):
    bot.reply_to(message, f"🪪 *YOUR TELEGRAM USER ID:* `{message.from_user.id}` ⚡️", parse_mode="Markdown")

# ------------------------------------------------------------------------------
# 7. ADMIN & CHANNEL COMMANDS
# ------------------------------------------------------------------------------

@bot.message_handler(commands=['setpayout'])
def set_payout_cmd(message):
    if not is_owner(message.from_user.id):
        return
    try:
        cid = int(message.text.split()[1])
        bot_config["payout_channel"] = cid
        save_config(bot_config)
        bot.reply_to(message, f"✅ Payout/Review channel updated to `{cid}`!", parse_mode="Markdown")
    except Exception:
        bot.reply_to(message, f"⚠️ Current Payout Channel: `{get_payout_channel()}`\nUsage: `/setpayout -100xxxxxxxxxx`", parse_mode="Markdown")

@bot.message_handler(commands=['channel'])
def set_channel_prompt(message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, "⛔️ Owner only.")
        return
    current_count = len(bot_config.get("required_channels", []))
    if current_count >= MAX_CHANNELS:
        bot.reply_to(message, f"⚠️ Limit of {MAX_CHANNELS} channels reached.")
        return
    waiting_for_channel_forward.add(message.from_user.id)
    bot.reply_to(message, "📢 *[CHANNEL SETUP]*\nForward any post/message from your channel here now.", parse_mode="Markdown")

@bot.message_handler(commands=['channels'])
def list_channels_cmd(message):
    if not is_owner(message.from_user.id):
        return
    show_channel_manager(message.chat.id, None)

def show_channel_manager(chat_id, message_id=None):
    channels = bot_config.get("required_channels", [])
    markup = types.InlineKeyboardMarkup(row_width=1)
    if not channels:
        text = f"📢 *[CHANNEL MANAGER]*\nNo force-join channels configured (0/10).\n\n💳 *Payout Channel ID:* `{get_payout_channel()}`"
    else:
        text = f"📢 *[CHANNEL MANAGER]* ({len(channels)}/{MAX_CHANNELS} Active)\n💳 *Payout Channel ID:* `{get_payout_channel()}`\n\n"
        for i, ch in enumerate(channels, 1):
            title = escape_markdown(ch.get('title', 'Channel'))
            text += f"{i}. *{title}* (`{escape_markdown(str(ch.get('id')))}`)\n"
            markup.add(types.InlineKeyboardButton(f"🗑 Remove: {ch.get('title', 'Channel')[:20]}", callback_data=f"del_ch_{ch.get('id')}"))
    if len(channels) < MAX_CHANNELS:
        markup.add(types.InlineKeyboardButton("➕ Add Force-Join Channel", callback_data="add_new_channel_btn"))
    markup.add(types.InlineKeyboardButton("🔙 Back to Main Menu", callback_data="btn_main_menu"))

    if message_id:
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, parse_mode="Markdown", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown", reply_markup=markup)
    else:
        bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown", reply_markup=markup)

@bot.message_handler(func=lambda msg: msg.from_user.id in waiting_for_channel_forward and msg.forward_from_chat is not None)
def handle_channel_forward(message):
    user_id = message.from_user.id
    chat = message.forward_from_chat
    waiting_for_channel_forward.discard(user_id)

    if chat.type != 'channel':
        bot.reply_to(message, "❌ Must be a forwarded message from a **Channel**.")
        return

    channels = bot_config.get("required_channels", [])
    if len(channels) >= MAX_CHANNELS:
        bot.reply_to(message, "⚠️ Max channels reached.")
        return

    channel_id = chat.id
    channel_title = chat.title or "Channel"
    channel_username = chat.username
    invite_link = f"https://t.me/{channel_username}" if channel_username else None

    if not invite_link:
        try:
            link_obj = bot.create_chat_invite_link(channel_id)
            invite_link = link_obj.invite_link
        except Exception:
            pass

    channels.append({"id": channel_id, "title": channel_title, "username": channel_username, "invite_link": invite_link})
    bot_config["required_channels"] = channels
    save_config(bot_config)
    bot.reply_to(message, f"✅ Channel *{escape_markdown(channel_title)}* added successfully!", parse_mode="Markdown")

@bot.message_handler(commands=['add'])
def add_user_cmd(message):
    if not is_owner(message.from_user.id):
        return
    try:
        parts = message.text.split()
        uid = int(parts[1])
        days = int(parts[2]) if len(parts) > 2 else 0
        if days > 0:
            expiry = time.time() + (days * 86400)
            allowed_users[str(uid)] = expiry
            dur_text = f"{days} Day(s)"
        else:
            allowed_users[str(uid)] = None
            dur_text = "Unlimited"
        save_users(allowed_users)
        bot.reply_to(message, f"✅ User `{uid}` authorized for *{dur_text}*!", parse_mode="Markdown")
        try:
            bot.send_message(uid, f"🎉 *[ACCESS APPROVED]*\nYour hosting access has been approved for *{dur_text}*! Type /start", parse_mode="Markdown")
        except Exception:
            pass
    except Exception:
        bot.reply_to(message, "⚠️ Usage: `/add <userid> [days]` (e.g., `/add 123456 7` or `/add 123456` for unlimited)", parse_mode="Markdown")

@bot.message_handler(commands=['remove'])
def remove_user_cmd(message):
    if not is_owner(message.from_user.id):
        return
    try:
        uid = int(message.text.split()[1])
        if str(uid) in allowed_users and uid != OWNER_ID:
            allowed_users.pop(str(uid), None)
            save_users(allowed_users)
            count = stop_and_cleanup_user_bots(uid)
            bot.reply_to(message, f"🗑 User `{uid}` removed & `{count}` bot(s) unhosted.", parse_mode="Markdown")
    except Exception:
        bot.reply_to(message, "⚠️ Usage: `/remove <userid>`", parse_mode="Markdown")

# ------------------------------------------------------------------------------
# 8. PAYOUT CHANNEL & DEPLOYMENT ENGINE
# ------------------------------------------------------------------------------

@bot.message_handler(commands=['deploy', 'bots'])
def deploy_menu_cmd(message):
    user_id = message.from_user.id
    is_all_joined, missing = check_channel_subscriptions(user_id)
    if not is_all_joined:
        bot.reply_to(
            message,
            f"⚠️ Join {escape_markdown(MAIN_CHANNEL_USERNAME)} and all required channels first.",
            parse_mode="Markdown",
            reply_markup=get_join_channels_keyboard(missing)
        )
        return
    if not is_allowed_user(user_id):
        bot.reply_to(message, "⛔️ Access restricted or expired. Type /start to request access.")
        return
    show_my_bots(message.chat.id, user_id, None)

def show_my_bots(chat_id, user_id, message_id=None):
    markup = types.InlineKeyboardMarkup(row_width=1)
    
    if is_owner(user_id):
        target_bots = list(active_bots.values())
        title_header = "👑 *[ADMIN VIEW: ALL HOSTED BOTS]*\n\n"
    else:
        target_bots = [b for b_id, b in active_bots.items() if b['user_id'] == user_id]
        title_header = "🤖 *[YOUR DEPLOYED BOTS]*\n\n"

    text = title_header
    if not target_bots:
        text += "💤 No active bots deployed right now.\nClick below to deploy a new project!"
    else:
        for b in target_bots:
            status_emoji = "🟢 RUNNING" if b['process'].poll() is None else "🔴 STOPPED / CRASHED"
            owner_tag = f" (Owner ID: `{b['user_id']}`)" if is_owner(user_id) else ""
            safe_name = escape_markdown(b['name'])
            safe_cmd = escape_markdown(b['cmd'])
            text += f"▪️ *{safe_name}*{owner_tag}\n   ID: `{b['id']}` | Status: `{status_emoji}`\n   Cmd: `{safe_cmd}`\n\n"
            markup.add(
                types.InlineKeyboardButton(f"🛑 Stop & Delete: {b['name'][:20]}", callback_data=f"stop_bot_{b['id']}"),
                types.InlineKeyboardButton(f"📜 View Logs: {b['name'][:20]}", callback_data=f"logs_bot_{b['id']}")
            )

    markup.add(types.InlineKeyboardButton("📤 Deploy New Project", callback_data="btn_deploy_wizard"))
    markup.add(types.InlineKeyboardButton("🔙 Back to Main Menu", callback_data="btn_main_menu"))

    if message_id:
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, parse_mode="Markdown", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown", reply_markup=markup)
    else:
        bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown", reply_markup=markup)

def execute_approved_deployment(chat_id, user_id, source_path, project_name, is_git=False, repo_url=None):
    user_dir = get_user_workspace(user_id)
    proj_dir = os.path.join(user_dir, project_name)
    if os.path.exists(proj_dir):
        shutil.rmtree(proj_dir, ignore_errors=True)
    os.makedirs(proj_dir, exist_ok=True)

    if is_git and repo_url:
        try:
            res = subprocess.run(f"git clone {repo_url} {proj_dir}", shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            if res.returncode != 0:
                err_out = escape_markdown(res.stderr.decode()[-500:] if res.stderr else "Git clone failed.")
                bot.send_message(chat_id, f"❌ Git clone error:\n```\n{err_out}\n```", parse_mode="Markdown")
                return
        except Exception as e:
            bot.send_message(chat_id, f"❌ GitHub deployment error: {escape_markdown(str(e))}")
            return
    else:
        if source_path.endswith('.zip'):
            try:
                with zipfile.ZipFile(source_path, 'r') as zf:
                    zf.extractall(proj_dir)
            except Exception as e:
                bot.send_message(chat_id, f"❌ Failed to extract ZIP: {escape_markdown(str(e))}")
                return
        elif source_path.endswith(('.tar', '.tar.gz', '.tgz', '.gz')):
            try:
                with tarfile.open(source_path, 'r:*') as tf:
                    tf.extractall(proj_dir)
            except Exception as e:
                bot.send_message(chat_id, f"❌ Failed to extract tarball: {escape_markdown(str(e))}")
                return
        elif source_path.endswith(('.py', '.js', '.txt')):
            shutil.copy(source_path, proj_dir)
        else:
            bot.send_message(chat_id, "❌ Unsupported file format.")
            return

    entry_script = None
    for root, dirs, filenames in os.walk(proj_dir):
        for f in filenames:
            if f in ['main.py', 'bot.py', 'app.py', 'index.js', 'server.js']:
                entry_script = os.path.relpath(os.path.join(root, f), proj_dir)
                break
        if entry_script:
            break

    if not entry_script:
        for root, dirs, filenames in os.walk(proj_dir):
            for f in filenames:
                if f.endswith(('.py', '.js')):
                    entry_script = os.path.relpath(os.path.join(root, f), proj_dir)
                    break
            if entry_script:
                break

    if not entry_script:
        bot.send_message(chat_id, "❌ No executable script (.py or .js) found in project!")
        shutil.rmtree(proj_dir, ignore_errors=True)
        return

    if entry_script.endswith('.py'):
        run_cmd = f"python3 {entry_script}"
    elif entry_script.endswith('.js'):
        run_cmd = f"node {entry_script}"
    else:
        run_cmd = f"python3 {entry_script}"

    req_path = os.path.join(proj_dir, "requirements.txt")
    if os.path.exists(req_path):
        try:
            subprocess.run("pip install -r requirements.txt", shell=True, cwd=proj_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
        except Exception:
            pass

    pkg_path = os.path.join(proj_dir, "package.json")
    if os.path.exists(pkg_path):
        try:
            subprocess.run("npm install", shell=True, cwd=proj_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
        except Exception:
            pass

    safe_proj_name = escape_markdown(project_name)
    safe_run_cmd = escape_markdown(run_cmd)
    bot.send_message(chat_id, f"🚀 Launching *{safe_proj_name}* (`{safe_run_cmd}`)...\nValidating startup health...", parse_mode="Markdown")
    
    log_file_path = os.path.join(proj_dir, "bot_output.log")
    log_file = open(log_file_path, "w+", encoding="utf-8")

    proc = subprocess.Popen(
        run_cmd,
        shell=True,
        cwd=proj_dir,
        stdout=log_file,
        stderr=subprocess.STDOUT
    )

    time.sleep(4.0)
    poll_code = proc.poll()
    bot_id = f"{user_id}_{int(time.time())}"

    if poll_code is not None:
        log_file.seek(0)
        error_output = log_file.read()
        log_file.close()
        
        err_msg = escape_markdown(error_output[-2000:] if error_output else "Process exited immediately with non-zero status code.")
        bot.send_message(
            chat_id,
            f"❌ *[DEPLOYMENT FAILED / CRASHED]*\n\n"
            f"Project *{safe_proj_name}* failed to start:\n"
            f"```\n{err_msg}\n```\n"
            f"Please check your code, fix the error, and redeploy.",
            parse_mode="Markdown"
        )
        shutil.rmtree(proj_dir, ignore_errors=True)
        return

    active_bots[bot_id] = {
        'id': bot_id,
        'user_id': user_id,
        'name': project_name,
        'cmd': run_cmd,
        'process': proc,
        'dir': proj_dir,
        'log_path': log_file_path,
        'started_at': time.time()
    }

    bot.send_message(
        chat_id,
        f"✅ *[DEPLOYED & HOSTED SUCCESSFULLY]* 🟢\n\n"
        f"📌 *Project Name:* {safe_proj_name}\n"
        f"🆔 *Bot ID:* `{bot_id}`\n"
        f"⚙️ *Command:* `{safe_run_cmd}`\n\n"
        f"Your bot is running successfully. Use `/bots` to manage it anytime!",
        parse_mode="Markdown"
    )

def send_to_payout_channel_for_review(dep_id: str):
    dep = pending_deployments.get(dep_id)
    if not dep:
        return

    payout_cid = get_payout_channel()
    uid = dep['user_id']
    uname = f"@{dep['username']}" if dep.get('username') else "None"
    fname = escape_markdown(dep.get('first_name', 'User'))
    pname = escape_markdown(dep.get('proj_name', 'Project'))
    plan_txt = get_user_expiry_text(uid)

    caption = (
        f"📥 *[NEW BOT DEPLOYMENT SUBMISSION]*\n"
        f"══════════════════════════════════\n"
        f"👤 *User:* {fname} ({escape_markdown(uname)})\n"
        f"🆔 *User ID:* `{uid}`\n"
        f"🎟 *Plan:* `{plan_txt}`\n"
        f"📦 *Project:* `{pname}`\n"
        f"🔖 *Submission ID:* `{dep_id}`\n"
        f"══════════════════════════════════\n"
        f"Admins: Review the attached project and Approve or Reject below:"
    )

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("✅ Approve & Deploy", callback_data=f"dep_approve_{dep_id}"),
        types.InlineKeyboardButton("❌ Reject Submission", callback_data=f"dep_reject_{dep_id}")
    )

    try:
        if dep['type'] == 'file' and dep.get('file_path') and os.path.exists(dep['file_path']):
            with open(dep['file_path'], "rb") as fdoc:
                bot.send_document(payout_cid, fdoc, caption=caption, parse_mode="Markdown", reply_markup=markup)
        else:
            repo_info = f"\n🔗 *GitHub Repo:* `{escape_markdown(dep.get('repo_url', ''))}`" if dep.get('repo_url') else ""
            bot.send_message(payout_cid, caption + repo_info, parse_mode="Markdown", reply_markup=markup)
    except Exception as e:
        logger.error(f"Failed to send submission to payout channel {payout_cid}: {e}")
        try:
            if dep['type'] == 'file' and dep.get('file_path') and os.path.exists(dep['file_path']):
                with open(dep['file_path'], "rb") as fdoc:
                    bot.send_document(OWNER_ID, fdoc, caption=caption, parse_mode="Markdown", reply_markup=markup)
            else:
                bot.send_message(OWNER_ID, caption, parse_mode="Markdown", reply_markup=markup)
        except Exception as e2:
            logger.error(f"Fallback DM to OWNER_ID failed: {e2}")

@bot.message_handler(content_types=['document'])
def handle_document_deploy(message):
    user_id = message.from_user.id
    is_all_joined, missing = check_channel_subscriptions(user_id)
    if not is_all_joined:
        bot.reply_to(
            message,
            f"⚠️ Join {escape_markdown(MAIN_CHANNEL_USERNAME)} and all required channels first.",
            parse_mode="Markdown",
            reply_markup=get_join_channels_keyboard(missing)
        )
        return
    if not is_allowed_user(user_id):
        bot.reply_to(message, "⛔️ You are not authorized or your subscription has expired. Type /start to request access.")
        return

    doc = message.document
    filename = doc.file_name
    valid_exts = ('.zip', '.tar', '.gz', '.tgz', '.py', '.js', '.txt')
    if not filename.endswith(valid_exts):
        bot.reply_to(message, "❌ Supported formats: `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.py`, `.js`, `.txt`")
        return

    try:
        file_info = bot.get_file(doc.file_id)
        downloaded = bot.download_file(file_info.file_path)
        user_dir = get_user_workspace(user_id)
        local_path = os.path.join(user_dir, filename)
        with open(local_path, "wb") as f:
            f.write(downloaded)

        proj_name = filename
        for ext in ['.tar.gz', '.tgz', '.zip', '.tar', '.py', '.js', '.txt']:
            if proj_name.endswith(ext):
                proj_name = proj_name[:-len(ext)]
                break
        if not proj_name:
            proj_name = "bot_project"

        if is_owner(user_id):
            bot.reply_to(message, f"👑 *[OWNER DIRECT DEPLOY]*\nLaunching *{escape_markdown(filename)}* immediately...", parse_mode="Markdown")
            execute_approved_deployment(message.chat.id, user_id, local_path, proj_name, is_git=False)
            return

        dep_id = f"{user_id}_{int(time.time())}"
        pending_deployments[dep_id] = {
            'user_id': user_id,
            'chat_id': message.chat.id,
            'username': message.from_user.username,
            'first_name': message.from_user.first_name or "User",
            'type': 'file',
            'file_path': local_path,
            'file_id': doc.file_id,
            'proj_name': proj_name
        }

        send_to_payout_channel_for_review(dep_id)
        bot.reply_to(
            message,
            f"📨 *[SENT FOR ADMIN APPROVAL]*\n\n"
            f"📦 *File:* `{escape_markdown(filename)}`\n"
            f"🆔 *Request ID:* `{dep_id}`\n\n"
            f"Your bot file has been forwarded to the **Admin Review / Payout Channel**.\n"
            f"Once approved by an Admin, it will start automatically!",
            parse_mode="Markdown"
        )
    except Exception as e:
        bot.reply_to(message, f"❌ Submission error: {escape_markdown(str(e))}")

@bot.message_handler(func=lambda msg: not msg.text.startswith('/'))
def handle_text_deploy(message):
    user_id = message.from_user.id
    is_all_joined, missing = check_channel_subscriptions(user_id)
    if not is_all_joined:
        bot.reply_to(
            message,
            f"⚠️ Join {escape_markdown(MAIN_CHANNEL_USERNAME)} and all required channels first.",
            parse_mode="Markdown",
            reply_markup=get_join_channels_keyboard(missing)
        )
        return
    if not is_allowed_user(user_id):
        bot.reply_to(message, "⛔️ You are not authorized or your subscription has expired. Type /start to request access.")
        return

    text = message.text.strip()
    if "github.com" in text or text.endswith(".git"):
        repo_url = text.split()[0]
        proj_name = repo_url.rstrip("/").split("/")[-1].replace(".git", "")
        if not proj_name:
            proj_name = "github_bot"

        if is_owner(user_id):
            bot.reply_to(message, f"👑 *[OWNER DIRECT DEPLOY]*\nCloning *{escape_markdown(proj_name)}*...", parse_mode="Markdown")
            execute_approved_deployment(message.chat.id, user_id, None, proj_name, is_git=True, repo_url=repo_url)
            return

        dep_id = f"{user_id}_{int(time.time())}"
        pending_deployments[dep_id] = {
            'user_id': user_id,
            'chat_id': message.chat.id,
            'username': message.from_user.username,
            'first_name': message.from_user.first_name or "User",
            'type': 'git',
            'repo_url': repo_url,
            'proj_name': proj_name
        }
        send_to_payout_channel_for_review(dep_id)
        bot.reply_to(
            message,
            f"📨 *[GITHUB REPO SENT FOR ADMIN APPROVAL]*\n\n"
            f"🔗 *Repo:* `{escape_markdown(repo_url)}`\n"
            f"🆔 *Request ID:* `{dep_id}`\n\n"
            f"Your repository has been forwarded to the **Admin Review / Payout Channel**.",
            parse_mode="Markdown"
        )
    else:
        bot.reply_to(message, "💡 Send a `.zip` / `.tar` archive, script file, or a GitHub repository URL to submit your bot for hosting!")

# ------------------------------------------------------------------------------
# 9. CALLBACK QUERY HANDLERS (IMMEDIATE ACKNOWLEDGEMENT & ERROR-FREE UI)
# ------------------------------------------------------------------------------

@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user_id = call.from_user.id

    if call.data == "verify_membership":
        bot.answer_callback_query(call.id, "Checking membership...")
        is_all_joined, missing = check_channel_subscriptions(user_id)
        if is_all_joined:
            if is_allowed_user(user_id):
                try:
                    bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
                except Exception:
                    bot.send_message(call.message.chat.id, get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
            else:
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("📩 Request Admin Approval", callback_data="send_auth_request"))
                try:
                    bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text="🎉 *[CHANNELS VERIFIED]*\nClick below to request timed hosting access from the Admin.", parse_mode="Markdown", reply_markup=markup)
                except Exception:
                    bot.send_message(call.message.chat.id, "🎉 *[CHANNELS VERIFIED]*\nClick below to request timed hosting access from the Admin.", parse_mode="Markdown", reply_markup=markup)
        else:
            bot.answer_callback_query(call.id, f"❌ You still need to join {MAIN_CHANNEL_USERNAME} and {len(missing)} required channel(s)!", show_alert=True)
        return

    # USER REQUESTS ADMIN ACCESS
    if call.data == "send_auth_request":
        bot.answer_callback_query(call.id, "Sending request to admin...")
        is_all_joined, missing = check_channel_subscriptions(user_id)
        if not is_all_joined:
            bot.answer_callback_query(call.id, f"Join {MAIN_CHANNEL_USERNAME} first!", show_alert=True)
            return
        
        name = escape_markdown(f"{call.from_user.first_name} {call.from_user.last_name or ''}".strip())
        uname = f"@{call.from_user.username}" if call.from_user.username else "None"

        admin_markup = types.InlineKeyboardMarkup(row_width=2)
        admin_markup.add(
            types.InlineKeyboardButton("✅ Approve 1 Day", callback_data=f"auth_time_{user_id}_1"),
            types.InlineKeyboardButton("✅ Approve 7 Days", callback_data=f"auth_time_{user_id}_7")
        )
        admin_markup.add(
            types.InlineKeyboardButton("✅ Approve 20 Days", callback_data=f"auth_time_{user_id}_20"),
            types.InlineKeyboardButton("♾ Lifetime Access", callback_data=f"auth_time_{user_id}_0")
        )
        admin_markup.add(
            types.InlineKeyboardButton("❌ Reject Request", callback_data=f"auth_deny_{user_id}")
        )

        try:
            bot.send_message(
                OWNER_ID,
                f"🔔 *[NEW HOSTING ACCESS REQUEST]*\n"
                f"══════════════════════════════════\n"
                f"👤 *User:* {name} ({escape_markdown(uname)})\n"
                f"🆔 *User ID:* `{user_id}`\n"
                f"══════════════════════════════════\n"
                f"Select access duration to approve (bots auto-unhost when time expires):",
                parse_mode="Markdown",
                reply_markup=admin_markup
            )
            try:
                bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text="⏳ Access request sent to Admin.\nYou will be notified once approved with your plan duration.")
            except Exception:
                pass
        except Exception as e:
            logger.error(f"Failed to send auth request: {e}")
        return

    # ADMIN APPROVES TIMED ACCESS
    if call.data.startswith("auth_time_"):
        if not is_owner(user_id):
            bot.answer_callback_query(call.id, "⛔ Admin only.", show_alert=True)
            return
        bot.answer_callback_query(call.id, "Processing approval...")
        parts = call.data.split("_")
        target = int(parts[2])
        days = int(parts[3])

        if days > 0:
            expiry_ts = time.time() + (days * 86400)
            allowed_users[str(target)] = expiry_ts
            exp_dt = datetime.fromtimestamp(expiry_ts).strftime("%Y-%m-%d %H:%M")
            dur_label = f"{days} Day(s) (Expires: {exp_dt})"
        else:
            allowed_users[str(target)] = None
            dur_label = "Lifetime (Unlimited)"

        save_users(allowed_users)

        try:
            base_txt = call.message.caption if call.message.caption else (call.message.text if call.message.text else "Access Request")
            if call.message.caption:
                bot.edit_message_caption(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    caption=base_txt + f"\n\n🟢 *APPROVED:* `{dur_label}`",
                    parse_mode="Markdown"
                )
            else:
                bot.edit_message_text(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    text=base_txt + f"\n\n🟢 *APPROVED:* `{dur_label}`",
                    parse_mode="Markdown"
                )
        except Exception as e:
            logger.error(f"Failed to edit admin approval message: {e}")

        try:
            bot.send_message(
                target,
                f"🎉 *[ACCESS APPROVED]*\n\n"
                f"Your hosting access has been granted by the Admin!\n"
                f"⏳ *Plan Duration:* `{dur_label}`\n\n"
                f"⚠️ *Note:* When your plan expires, your bots will automatically unhost and access will be revoked.\n"
                f"Type /start to open your dashboard!",
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"Failed to notify user {target}: {e}")
        return

    if call.data.startswith("auth_deny_"):
        if not is_owner(user_id):
            bot.answer_callback_query(call.id, "⛔ Admin only.", show_alert=True)
            return
        bot.answer_callback_query(call.id, "Denying request...")
        target = int(call.data.replace("auth_deny_", ""))
        try:
            base_txt = call.message.caption if call.message.caption else (call.message.text if call.message.text else "Access Request")
            if call.message.caption:
                bot.edit_message_caption(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    caption=base_txt + f"\n\n🔴 *STATUS: REJECTED*",
                    parse_mode="Markdown"
                )
            else:
                bot.edit_message_text(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    text=base_txt + f"\n\n🔴 *STATUS: REJECTED*",
                    parse_mode="Markdown"
                )
        except Exception:
            pass

        try:
            bot.send_message(target, "🚫 *[ACCESS DENIED]*\nYour hosting access request was rejected by the Admin.", parse_mode="Markdown")
        except Exception:
            pass
        return

    # PAYOUT CHANNEL DEPLOYMENT APPROVAL / REJECTION
    if call.data.startswith("dep_approve_"):
        if not is_owner(user_id):
            bot.answer_callback_query(call.id, "⛔ Only Admin can approve deployments!", show_alert=True)
            return
        bot.answer_callback_query(call.id, "Approving deployment...")
        dep_id = call.data.replace("dep_approve_", "")
        dep = pending_deployments.pop(dep_id, None)
        if not dep:
            bot.answer_callback_query(call.id, "⚠️ Submission already processed or expired.", show_alert=True)
            return

        try:
            if call.message.caption:
                bot.edit_message_caption(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    caption=call.message.caption + f"\n\n🟢 *APPROVED & DEPLOYED BY ADMIN*",
                    parse_mode="Markdown"
                )
            else:
                bot.edit_message_text(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    text=call.message.text + f"\n\n🟢 *APPROVED & DEPLOYED BY ADMIN*",
                    parse_mode="Markdown"
                )
        except Exception:
            pass

        try:
            bot.send_message(
                dep['chat_id'],
                f"✅ *[DEPLOYMENT APPROVED]*\nYour project *{escape_markdown(dep['proj_name'])}* was approved by the Admin! Starting now...",
                parse_mode="Markdown"
            )
        except Exception:
            pass

        if dep['type'] == 'git':
            execute_approved_deployment(dep['chat_id'], dep['user_id'], None, dep['proj_name'], is_git=True, repo_url=dep['repo_url'])
        else:
            execute_approved_deployment(dep['chat_id'], dep['user_id'], dep['file_path'], dep['proj_name'], is_git=False)
        return

    if call.data.startswith("dep_reject_"):
        if not is_owner(user_id):
            bot.answer_callback_query(call.id, "⛔ Only Admin can reject deployments!", show_alert=True)
            return
        bot.answer_callback_query(call.id, "Rejecting submission...")
        dep_id = call.data.replace("dep_reject_", "")
        dep = pending_deployments.pop(dep_id, None)
        if not dep:
            bot.answer_callback_query(call.id, "⚠️ Submission already processed.", show_alert=True)
            return

        if dep.get('file_path') and os.path.exists(dep['file_path']):
            try:
                os.remove(dep['file_path'])
            except Exception:
                pass

        try:
            if call.message.caption:
                bot.edit_message_caption(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    caption=call.message.caption + f"\n\n🔴 *REJECTED BY ADMIN*",
                    parse_mode="Markdown"
                )
            else:
                bot.edit_message_text(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    text=call.message.text + f"\n\n🔴 *REJECTED BY ADMIN*",
                    parse_mode="Markdown"
                )
        except Exception:
            pass

        try:
            bot.send_message(
                dep['chat_id'],
                f"🚫 *[DEPLOYMENT REJECTED]*\nYour project *{escape_markdown(dep['proj_name'])}* was rejected by the Admin during review.",
                parse_mode="Markdown"
            )
        except Exception:
            pass
        return

    is_all_joined, missing = check_channel_subscriptions(user_id)
    if not is_all_joined:
        bot.answer_callback_query(call.id, f"⚠️ Join {MAIN_CHANNEL_USERNAME} first!", show_alert=True)
        return

    if call.data in ["btn_my_bots", "btn_deploy_wizard", "btn_deploy_menu"]:
        bot.answer_callback_query(call.id)
        text = (
            "📤 *[DEPLOYMENT WIZARD]*\n\n"
            "Send one of the following directly in this chat:\n"
            "1. An archive file (`.zip`, `.tar`, `.tar.gz`, `.tgz`).\n"
            "2. A script file (`.py`, `.js`, `.txt`).\n"
            "3. A GitHub repository URL (`https://github.com/...`).\n\n"
            "📨 Your project will be sent to the **Admin Payout/Review Channel** for approval before launching."
        )
        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton("🤖 View My Bots", callback_data="view_my_bots_list"),
            types.InlineKeyboardButton("🔙 Back to Main Menu", callback_data="btn_main_menu")
        )
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=markup)
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=markup)
        return

    if call.data == "view_my_bots_list":
        bot.answer_callback_query(call.id)
        show_my_bots(call.message.chat.id, user_id, call.message.message_id)
        return

    if call.data == "btn_admin_panel":
        if not is_owner(user_id):
            bot.answer_callback_query(call.id, "⛔ Admin only.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        text = (
            "👑 *[ADMIN CONTROL PANEL]*\n\n"
            f"▪️ Active Bots Running: `{len(active_bots)}`\n"
            f"▪️ Pending Reviews: `{len(pending_deployments)}`\n"
            f"▪️ Authorized Users: `{len(allowed_users)}`\n"
            f"▪️ Payout Channel ID: `{get_payout_channel()}`\n"
            f"▪️ Main Force-Join: `{escape_markdown(MAIN_CHANNEL_USERNAME)}`\n\n"
            "Use `/add <userid> <days>` to grant timed access (e.g., `/add 123456 7`)."
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("🤖 View All Deployed Bots", callback_data="view_my_bots_list"),
            types.InlineKeyboardButton("📢 Channel Manager", callback_data="btn_channel_info"),
            types.InlineKeyboardButton("👥 Authorized Users & Expiry", callback_data="btn_list_users"),
            types.InlineKeyboardButton("🔙 Back to Main Menu", callback_data="btn_main_menu")
        )
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=markup)
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=markup)
        return

    if call.data.startswith("stop_bot_"):
        bot_id = call.data.replace("stop_bot_", "")
        if bot_id in active_bots:
            b = active_bots[bot_id]
            if b['user_id'] != user_id and not is_owner(user_id):
                bot.answer_callback_query(call.id, "⛔ Security Alert: You can only delete your own bots!", show_alert=True)
                return
            try:
                b['process'].terminate()
            except Exception:
                pass
            shutil.rmtree(b['dir'], ignore_errors=True)
            del active_bots[bot_id]
            bot.answer_callback_query(call.id, "Bot stopped and deleted successfully!")
            show_my_bots(call.message.chat.id, user_id, call.message.message_id)
        else:
            bot.answer_callback_query(call.id, "Bot already stopped or not found.", show_alert=True)
            show_my_bots(call.message.chat.id, user_id, call.message.message_id)
        return

    if call.data.startswith("logs_bot_"):
        bot_id = call.data.replace("logs_bot_", "")
        if bot_id in active_bots:
            b = active_bots[bot_id]
            if b['user_id'] != user_id and not is_owner(user_id):
                bot.answer_callback_query(call.id, "⛔ Access denied!", show_alert=True)
                return
            bot.answer_callback_query(call.id)
            log_path = b.get('log_path')
            log_text = "No logs generated yet."
            if log_path and os.path.exists(log_path):
                try:
                    with open(log_path, "r", encoding="utf-8") as lf:
                        log_text = escape_markdown(lf.read()[-3000:])
                except Exception:
                    pass
            
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("🔙 Back to My Bots", callback_data="view_my_bots_list"))
            text = f"📜 *[LOGS: {escape_markdown(b['name'])}]*\n```\n{log_text}\n```"
            try:
                bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=markup)
            except Exception:
                bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=markup)
        else:
            bot.answer_callback_query(call.id, "Bot not active.", show_alert=True)
        return

    if call.data == "btn_channel_info":
        if not is_owner(user_id):
            return
        bot.answer_callback_query(call.id)
        show_channel_manager(call.message.chat.id, call.message.message_id)
        return

    if call.data == "add_new_channel_btn":
        if not is_owner(user_id):
            return
        waiting_for_channel_forward.add(user_id)
        bot.answer_callback_query(call.id, "Forward a message from your channel now.")
        bot.send_message(call.message.chat.id, "📢 Forward any post from your required channel now.")
        return

    if call.data.startswith("del_ch_"):
        if not is_owner(user_id):
            return
        ch_id_raw = call.data.replace("del_ch_", "")
        channels = bot_config.get("required_channels", [])
        bot_config["required_channels"] = [c for c in channels if str(c.get("id")) != ch_id_raw]
        save_config(bot_config)
        bot.answer_callback_query(call.id, "Channel removed successfully!")
        show_channel_manager(call.message.chat.id, call.message.message_id)
        return

    if not is_allowed_user(user_id):
        bot.answer_callback_query(call.id, "⛔ Access denied or expired.", show_alert=True)
        return

    if call.data == "btn_main_menu":
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
        except Exception:
            bot.send_message(call.message.chat.id, get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
        return

    elif call.data == "btn_status":
        bot.answer_callback_query(call.id)
        uptime = get_uptime()
        user_bots_count = len([b for b_id, b in active_bots.items() if b['user_id'] == user_id])
        plan_status = get_user_expiry_text(user_id)
        text = (
            f"🟢 *SERVER STATUS:* `ONLINE`\n"
            f"⏳ *UPTIME:* `{uptime}`\n"
            f"🤖 *YOUR ACTIVE BOTS:* `{user_bots_count}`\n"
            f"🎟 *YOUR ACCESS PLAN:* `{plan_status}`"
        )
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        return

    elif call.data == "btn_myid":
        bot.answer_callback_query(call.id)
        text = f"🪪 *YOUR USER ID:* `{user_id}`"
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        return

    elif call.data == "btn_help":
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
        except Exception:
            bot.send_message(call.message.chat.id, get_help_text(user_id), parse_mode="Markdown", reply_markup=get_main_menu_keyboard(user_id))
        return

    elif call.data == "btn_list_users":
        if not is_owner(user_id):
            return
        bot.answer_callback_query(call.id)
        lines = []
        for uid_str in allowed_users:
            lines.append(f"▪️ `{uid_str}` — {get_user_expiry_text(int(uid_str))}")
        lst = "\n".join(lines) if lines else "No users."
        text = f"👥 *[AUTHORIZED USERS & EXPIRY]*\n\n{lst}"
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text=text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown", reply_markup=get_back_keyboard())
        return

# ------------------------------------------------------------------------------
# 10. MAIN POLLING LOOP & BACKGROUND WATCHER
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    watcher = threading.Thread(target=expiration_watcher_loop, daemon=True)
    watcher.start()
    logger.info("⚡️ Radualph Enterprise Host v20.0 is online (Instant Callback Ack & Timed Plans active)...")
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60)
        except Exception as e:
            logger.error(f"Polling exception: {e}")
            time.sleep(3)
