import discord
from discord.ext import commands, tasks
import datetime
import json
import os
from dotenv import load_dotenv
import shutil

load_dotenv()

# --- データファイル設定 ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_FILE = os.path.join(BASE_DIR, 'data.template.json')
DATA_FILE = os.path.join(BASE_DIR, 'data.json')

# data.jsonがなければテンプレートからコピーする
if not os.path.exists(DATA_FILE):
    print(f"'{DATA_FILE}' が見つからないため、'{TEMPLATE_FILE}' から作成します。")
    shutil.copyfile(TEMPLATE_FILE, DATA_FILE)

# --- データ操作関数 ---
def load_data():
    with open(DATA_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_data(data):
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False) # ensure_ascii=False を追加すると日本語がそのまま保存される

# --- グローバル変数 ---
data = load_data()
user_join_times = {}

# --- Botの基本設定 ---
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

# --- 定期処理 ---
@tasks.loop(hours=1)
async def reset_check():
    global data # グローバル変数のdataを更新するため宣言
    now = datetime.datetime.now()

    # 毎週月曜日の0時に週データをリセット
    # now.weekday() == 0 は月曜日
    if now.weekday() == 0 and now.hour == 0:
        print("🌀 Weekly reset!")
        data["weekly"] = {}
        save_data(data)

    # 毎月1日の0時に月データをリセットし、先月分をアーカイブする
    if now.day == 1 and now.hour == 0:
        print("🌀 Monthly reset check...")
        # 1日前の日付を取得することで、確実に先月の年月を取得する
        last_month_date = now - datetime.timedelta(days=1)
        archive_key = last_month_date.strftime("%Y-%m") # "2025-07" のような形式

        # 先月のデータが存在する場合のみアーカイブ処理を行う
        if data["monthly"]:
            # "monthly_archives" キーがなければ作成
            if "monthly_archives" not in data:
                data["monthly_archives"] = {}
            
            # 先月のデータをアーカイブに保存
            data["monthly_archives"][archive_key] = data["monthly"]
            print(f"✅ Archived monthly data for {archive_key}.")

        # 当月のデータをリセット
        data["monthly"] = {}
        save_data(data)
        print("🎉 New month started! Monthly data has been reset.")


# --- イベント処理 ---
@bot.event
async def on_ready():
    print(f'Bot起動: {bot.user}')
    reset_check.start()

@bot.event
async def on_voice_state_update(member, before, after):
    global data # グローバル変数のdataを更新するため宣言
    if member.bot:
        return

    if before.channel != after.channel:
        now = datetime.datetime.now()
        user_id_str = str(member.id)

        # チャンネルに参加した時
        if after.channel is not None:
            if member.id not in user_join_times:
                user_join_times[member.id] = now
                print(f"{member.name} さんが自動で計測開始しました。")
        # チャンネルから退出した時
        elif before.channel is not None:
            if member.id in user_join_times:
                join_time = user_join_times.pop(member.id)
                elapsed = (now - join_time).total_seconds()

                # データを更新（キーがなければ作成するように.get()を使用）
                data["total"][user_id_str] = data["total"].get(user_id_str, 0) + elapsed
                data["weekly"][user_id_str] = data["weekly"].get(user_id_str, 0) + elapsed
                data["monthly"][user_id_str] = data["monthly"].get(user_id_str, 0) + elapsed
                save_data(data)
                print(f"{member.name} さんが自動で計測停止しました。通話時間：{int(elapsed)}秒")

# --- 共通のランキング表示関数 ---
async def create_ranking_message(ctx, title, time_data):
    if not time_data:
        return f"**{title}**\nまだ誰も作業していません。"

    # 現在通話中のユーザー時間を加算するのは累計と今月のランキングのみ
    current_time_data = time_data.copy()
    if title in ["作業時間 累計ランキング", "作業時間 今月ランキング"]:
        now = datetime.datetime.now()
        for user_id, join_time in user_join_times.items():
            elapsed = (now - join_time).total_seconds()
            current_time_data[str(user_id)] = current_time_data.get(str(user_id), 0) + elapsed

    sorted_times = sorted(current_time_data.items(), key=lambda x: x[1], reverse=True)
    
    msg = f"**{title}**\n"
    for i, (user_id_str, seconds) in enumerate(sorted_times[:10], start=1):
        try:
            member = await ctx.guild.fetch_member(int(user_id_str))
            name = member.display_name
        except discord.NotFound:
            name = f"不明なUser({user_id_str[-4:]})"
        
        total_seconds = int(seconds)
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        sec = total_seconds % 60
        
        time_str = f"{hours}時間{minutes}分{sec}秒" if hours > 0 else f"{minutes}分{sec}秒"
        
        msg += f"{i}. {name} - {time_str}\n"
    
    return msg

# --- コマンド ---
@bot.command()
async def rank(ctx):
    """累計の作業時間ランキングを表示します。"""
    msg = await create_ranking_message(ctx, "作業時間 累計ランキング", data["total"])
    await ctx.send(msg)

@bot.command()
async def rank_month(ctx, year_month: str = None):
    """
    月間の作業時間ランキングを表示します。
    引数なし: 今月のランキング
    引数あり (例: 2025-07): 指定された月のランキング
    """
    if year_month is None:
        # 引数がない場合は今月のランキングを表示
        msg = await create_ranking_message(ctx, "作業時間 今月ランキング", data["monthly"])
        await ctx.send(msg)
    else:
        # 引数がある場合は過去のアーカイブから探す
        try:
            # 正規表現などでYYYY-MMの形式をチェックするとより丁寧
            if "monthly_archives" in data and year_month in data["monthly_archives"]:
                archive_data = data["monthly_archives"][year_month]
                msg = await create_ranking_message(ctx, f"作業時間 {year_month} ランキング", archive_data)
                await ctx.send(msg)
            else:
                await ctx.send(f"`{year_month}` のデータは見つかりませんでした。\n"
                             f"利用可能なアーカイブ: `{'`, `'.join(data.get('monthly_archives', {}).keys())}`")
        except Exception as e:
            await ctx.send(f"エラーが発生しました。引数の形式が正しいか確認してください (例: `!rank_month 2025-07`)。")
            print(e)


# --- Botの実行 ---
TOKEN = os.getenv("DISCORD_TOKEN")
if TOKEN is None:
    print("エラー: DISCORD_TOKENが設定されていません。.envファイルを確認してください。")
else:
    bot.run(TOKEN)