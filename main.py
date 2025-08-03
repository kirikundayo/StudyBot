import discord
from discord.ext import commands, tasks
import datetime
import json
import os
from dotenv import load_dotenv
import shutil # ファイル操作（コピー）のために追加

load_dotenv()

# --- データファイル設定 ---
# このスクリプト(main.py)が存在するディレクトリの絶対パスを取得
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

TEMPLATE_FILE = os.path.join(BASE_DIR, 'data.template.json') # テンプレートへの絶対パス
DATA_FILE = os.path.join(BASE_DIR, 'data.json')      # データファイルへの絶対パス

# data.jsonがなければテンプレートからコピーする
if not os.path.exists(DATA_FILE):
    print(f"'{DATA_FILE}' が見つからないため、'{TEMPLATE_FILE}' から作成します。")
    shutil.copyfile(TEMPLATE_FILE, DATA_FILE)

# --- データ操作関数 ---
# データの読み込み
def load_data():
    with open(DATA_FILE, 'r', encoding='utf-8') as f: # 文字化け防止に encoding を追加
        return json.load(f)

# データの保存
def save_data(data):
    with open(DATA_FILE, 'w', encoding='utf-8') as f: # こちらも encoding を追加
        json.dump(data, f, indent=4) # indent=4 を追加するとファイルが見やすくなる

# --- グローバル変数 ---
data = load_data()
user_join_times = {} # 通話参加時間を記録する辞書

# --- Botの基本設定 ---
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

# --- 定期処理 ---
@tasks.loop(hours=1)
async def reset_check():
    now = datetime.datetime.now()
    # 毎週月曜日の0時に週データをリセット
    if now.weekday() == 0 and now.hour == 0:
        print("🌀 Weekly reset!")
        data["weekly"] = {}
        save_data(data)
    # 毎月1日の0時に月データをリセット
    if now.day == 1 and now.hour == 0:
        print("🌀 Monthly reset!")
        data["monthly"] = {}
        save_data(data)

# --- イベント処理 ---
@bot.event
async def on_ready():
    print(f'Bot起動: {bot.user}')
    reset_check.start()

@bot.event
async def on_voice_state_update(member, before, after):
    # ボット自身のアクションは無視
    if member.bot:
        return

    # チャンネルへの出入りを検知
    if before.channel != after.channel:
        # チャンネルに参加した時
        if after.channel is not None:
            if member.id not in user_join_times:
                user_join_times[member.id] = datetime.datetime.now()
                print(f"{member.name} さんが自動で計測開始しました。")
        # チャンネルから退出した時
        elif before.channel is not None:
            if member.id in user_join_times:
                leave_time = datetime.datetime.now()
                join_time = user_join_times.pop(member.id) # .popで値を取得しつつ削除
                elapsed = (leave_time - join_time).total_seconds()

                user_id_str = str(member.id)
                data["total"][user_id_str] = data["total"].get(user_id_str, 0) + elapsed
                data["weekly"][user_id_str] = data["weekly"].get(user_id_str, 0) + elapsed
                data["monthly"][user_id_str] = data["monthly"].get(user_id_str, 0) + elapsed
                save_data(data)
                print(f"{member.name} さんが自動で計測停止しました。通話時間：{int(elapsed)}秒")

# --- コマンド ---
@bot.command()
async def rank(ctx):
    now = datetime.datetime.now()
    
    # 保存済みの合計時間をコピー
    total_times = data["total"].copy()

    # 現在通話中のユーザーの経過時間をリアルタイムで加算して表示
    for user_id, join_time in user_join_times.items():
        elapsed = (now - join_time).total_seconds()
        total_times[str(user_id)] = total_times.get(str(user_id), 0) + elapsed
    
    if not total_times:
        await ctx.send("まだ誰も作業していません。")
        return

    # 時間の多い順にソート
    sorted_times = sorted(total_times.items(), key=lambda x: x[1], reverse=True)
    
    msg = "**作業時間 累計ランキング**\n"
    # 上位10人まで表示
    for i, (user_id_str, seconds) in enumerate(sorted_times[:10], start=1):
        try:
            member = await ctx.guild.fetch_member(int(user_id_str))
            name = member.display_name
        except discord.NotFound:
            name = f"不明なUser({user_id_str[-4:]})" # サーバーにいないメンバー
        
        total_seconds = int(seconds)
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        sec = total_seconds % 60
        
        time_str = f"{hours}時間{minutes}分{sec}秒" if hours > 0 else f"{minutes}分{sec}秒"
        
        msg += f"{i}. {name} - {time_str}\n"

    await ctx.send(msg)

# --- Botの実行 ---
TOKEN = os.getenv("DISCORD_TOKEN")
if TOKEN is None:
    print("エラー: DISCORD_TOKENが設定されていません。.envファイルを確認してください。")
else:
    bot.run(TOKEN)