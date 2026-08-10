import discord
from discord import app_commands
import aiosqlite
import matplotlib.pyplot as plt
import io
import random
import math

TOKEN = "THIS_IS_A_PLACEHOLDER_TOKEN_DONT_USE_THIS"
CLAN_NAME = "fxl"

match_queue = []

class MyBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        self.db_path = "elo_data.db"

    async def setup_hook(self):
        async with aiosqlite.connect(self.db_path) as db:
            # Tạo bảng players, mặc định elo là 1000 nếu chưa set
            await db.execute('''
                CREATE TABLE IF NOT EXISTS players (
                    discord_id TEXT PRIMARY KEY,
                    name TEXT,
                    elo INTEGER DEFAULT 1000,
                    kills INTEGER DEFAULT 0,
                    wins INTEGER DEFAULT 0,
                    losses INTEGER DEFAULT 0
                )
            ''')
            await db.execute('''
                CREATE TABLE IF NOT EXISTS elo_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    discord_id TEXT,
                    elo_change INTEGER,
                    reason TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await db.execute('''
                CREATE TABLE IF NOT EXISTS clan_stats (
                    clan_name TEXT PRIMARY KEY,
                    wars_won INTEGER DEFAULT 0,
                    total_clan_elo INTEGER DEFAULT 0
                )
            ''')
            await db.execute("INSERT OR IGNORE INTO clan_stats (clan_name, wars_won, total_clan_elo) VALUES (?, 0, 0)", (CLAN_NAME,))
            await db.commit()
        await self.tree.sync()

bot = MyBot()

@bot.event
async def on_ready():
    print(f"Bot đã đăng nhập với tên: {bot.user}")

# Hàm vẽ biểu đồ profile
def create_graph_image(discord_id):
    async def fetch_data():
        async with aiosqlite.connect(bot.db_path) as db:
            cursor = await db.execute('''
                SELECT elo_change, timestamp FROM elo_history 
                WHERE discord_id = ? ORDER BY timestamp ASC LIMIT 10
            ''', (discord_id,))
            rows = await cursor.fetchall()
            return rows

    rows = asyncio.run(fetch_data())
    if not rows:
        return None
    
    elo_values = [0]
    times = [0]
    current_elo = 0
    for change, ts in rows:
        current_elo += change
        elo_values.append(current_elo)
        times.append(len(times))

    plt.figure(figsize=(8, 3), facecolor='#2f3136')
    plt.plot(times, elo_values, color='#ff5555', linewidth=2)
    plt.fill_between(times, elo_values, color='#ff5555', alpha=0.1)
    
    plt.xlabel('Số trận gần nhất', color='#b9bbbe')
    plt.ylabel('ELO', color='#b9bbbe')
    plt.tick_params(axis='x', colors='#b9bbbe')
    plt.tick_params(axis='y', colors='#b9bbbe')
    plt.grid(color='#40444b', linestyle='--', linewidth=0.5)
    
    buf = io.BytesIO()
    plt.savefig(buf, format='png', transparent=True, bbox_inches='tight')
    buf.seek(0)
    plt.close()
    return discord.File(buf, filename="graph.png")

# ---------------- HÀM TIỆN ÍCH KIỂM TRA TỒN TẠI VÀ KHỞI TẠO NGƯỜI CHƠI ----------------
async def init_player_if_not_exists(db, member: discord.Member):
    # Kiểm tra xem người chơi đã có trong DB chưa. Nếu chưa, tạo mới với ELO = 1000
    cursor = await db.execute("SELECT elo FROM players WHERE discord_id = ?", (str(member.id),))
    row = await cursor.fetchone()
    if not row:
        await db.execute('''
            INSERT INTO players (discord_id, name, elo, kills, wins, losses) 
            VALUES (?, ?, 1000, 0, 0, 0)
        ''', (str(member.id), member.name))
        await db.commit()

# ---------------- PROFILE CÁ NHÂN ----------------
@bot.tree.command(name="profile", description="Xem thông tin chi tiết của người chơi")
async def profile(interaction: discord.Interaction, member: discord.Member = None):
    target = member if member else interaction.user
    await interaction.response.defer()

    async with aiosqlite.connect(bot.db_path) as db:
        # Tự động khởi tạo nếu chưa có data
        await init_player_if_not_exists(db, target)

        cursor = await db.execute("SELECT elo, kills, wins, losses FROM players WHERE discord_id = ?", (str(target.id),))
        row = await cursor.fetchone()
        
    if not row:
        return await interaction.followup.send(f"❌ Lỗi khi tải dữ liệu của {target.display_name}.")

    elo, kills, wins, losses = row
    total_games = wins + losses
    winrate = round((wins / total_games) * 100) if total_games > 0 else 0

    embed = discord.Embed(title=f"{target.display_name}'s Stats", color=0xff5555)
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="🏆 ELO", value=f"**{elo}**", inline=True)
    embed.add_field(name="📈 Winrate", value=f"{winrate}%", inline=True)
    embed.add_field(name="⚔️ Kills", value=str(kills), inline=True)
    embed.add_field(name="✅ Thắng", value=str(wins), inline=True)
    embed.add_field(name="💀 Thua", value=str(losses), inline=True)
    embed.add_field(name="📊 Tổng trận", value=str(total_games), inline=True)

    graph_file = create_graph_image(str(target.id))
    if graph_file:
        embed.set_image(url="attachment://graph.png")

    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Show My Stats", style=discord.ButtonStyle.secondary, custom_id="show_stats"))
    view.add_item(discord.ui.Button(label="Website Leaderboard", style=discord.ButtonStyle.link, url="https://google.com"))
    view.add_item(discord.ui.Button(label="Detailed Stats", style=discord.ButtonStyle.link, url="https://google.com"))

    await interaction.followup.send(embed=embed, file=graph_file, view=view)

# ---------------- WAR VÀ 1V1 ----------------
@bot.tree.command(name="war", description="Nhập kết quả trận War (Admin)")
async def war(interaction: discord.Interaction, result: str, player1: discord.Member, kills1: int, player2: discord.Member = None, kills2: int = 0):
    if not interaction.user.guild_permissions.administrator: return await interaction.response.send_message("❌ Không có quyền!", ephemeral=True)
    result = result.lower()
    if result not in ["win", "lose"]: return await interaction.response.send_message("❌ Chỉ là `win` hoặc `lose`", ephemeral=True)
    await interaction.response.defer()
    async with aiosqlite.connect(bot.db_path) as db:
        # Khởi tạo người chơi nếu chưa tồn tại
        await init_player_if_not_exists(db, player1)
        if player2: await init_player_if_not_exists(db, player2)

        players = [(player1, kills1)]
        if player2: players.append((player2, kills2))
        for p, k in players:
            await db.execute('''
                INSERT INTO players (discord_id, name, elo, kills) VALUES (?, ?, ?, ?) 
                ON CONFLICT(discord_id) DO UPDATE SET name = excluded.name, elo = elo + ?, kills = kills + ?
            ''', (str(p.id), p.name, k, k, k))
            await db.execute("INSERT INTO elo_history (discord_id, elo_change, reason) VALUES (?, ?, ?)", (str(p.id), k, f"War {result.upper()}"))
        if result == "win":
            await db.execute("UPDATE clan_stats SET wars_won = wars_won + 1, total_clan_elo = total_clan_elo + 50 WHERE clan_name = ?", (CLAN_NAME,))
        else:
            await db.execute("UPDATE clan_stats SET total_clan_elo = total_clan_elo - 30 WHERE clan_name = ?", (CLAN_NAME,))
        await db.commit()
    await interaction.followup.send(f"✅ Đã cập nhật War! Kết quả: **{result.upper()}**")

@bot.tree.command(name="1v1", description="Báo cáo kết quả trận 1v1")
async def duel(interaction: discord.Interaction, winner: discord.Member, loser: discord.Member, winner_kills: int = 0):
    if winner == loser: return await interaction.response.send_message("❌ Không thể tự đấu!", ephemeral=True)
    await interaction.response.defer()
    async with aiosqlite.connect(bot.db_path) as db:
        # Khởi tạo người chơi nếu chưa tồn tại
        await init_player_if_not_exists(db, winner)
        await init_player_if_not_exists(db, loser)

        elo_gain = 10 + winner_kills
        await db.execute('''
            INSERT INTO players (discord_id, name, elo, kills, wins) VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(discord_id) DO UPDATE SET name = excluded.name, elo = elo + ?, kills = kills + ?, wins = wins + 1
        ''', (str(winner.id), winner.name, elo_gain, winner_kills, elo_gain, winner_kills))
        await db.execute("INSERT INTO elo_history (discord_id, elo_change, reason) VALUES (?, ?, ?)", (str(winner.id), elo_gain, "1v1 Win"))
        await db.execute('''
            INSERT INTO players (discord_id, name, elo, losses) VALUES (?, ?, ?, 1)
            ON CONFLICT(discord_id) DO UPDATE SET name = excluded.name, elo = elo - 10, losses = losses + 1
        ''', (str(loser.id), loser.name, 10))
        await db.execute("INSERT INTO elo_history (discord_id, elo_change, reason) VALUES (?, ?, ?)", (str(loser.id), -10, "1v1 Lose"))
        await db.commit()
    await interaction.followup.send(f"⚔️ Kết quả 1v1: {winner.mention} thắng (+{elo_gain}), {loser.mention} thua (-10)")

@bot.tree.command(name="join", description="Tham gia hàng đợi ghép trận")
async def join_queue(interaction: discord.Interaction):
    if interaction.user in match_queue: return await interaction.response.send_message("❌ Đã có trong hàng đợi!", ephemeral=True)
    match_queue.append(interaction.user)
    await interaction.response.send_message(f"✅ {interaction.user.mention} đã tham gia! ({len(match_queue)} người chờ)")

@bot.tree.command(name="leave", description="Rời khỏi hàng đợi")
async def leave_queue(interaction: discord.Interaction):
    if interaction.user in match_queue:
        match_queue.remove(interaction.user)
        await interaction.response.send_message("✅ Đã rời hàng đợi.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ Bạn không có trong hàng đợi.", ephemeral=True)

@bot.tree.command(name="match", description="(Admin) Ghép 2 người ngẫu nhiên")
async def match_random(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator: return await interaction.response.send_message("❌ Chỉ Admin!", ephemeral=True)
    if len(match_queue) < 2: return await interaction.response.send_message("❌ Cần ít nhất 2 người.", ephemeral=True)
    p1 = random.choice(match_queue); match_queue.remove(p1)
    p2 = random.choice(match_queue); match_queue.remove(p2)
    await interaction.response.send_message(f"🎲 **{p1.mention}** vs **{p2.mention}**! Dùng `/1v1` báo kết quả.")

# ---------------- RANK NÂNG CẤP ----------------
class RankPaginator(discord.ui.View):
    def __init__(self, data, per_page=10):
        super().__init__(timeout=60)
        self.data = data
        self.per_page = per_page
        self.total_pages = math.ceil(len(data) / per_page)
        self.current_page = 0

    def get_page_content(self):
        start = self.current_page * self.per_page
        end = start + self.per_page
        page_data = self.data[start:end]
        
        embed = discord.Embed(
            title=f"🏆 Bảng Xếp Hạng ELO - Trang {self.current_page + 1}/{self.total_pages}",
            color=0x2b2d31
        )
        
        description = ""
        if len(page_data) >= 3:
            description += f"**🏆 Top 1**\n```diff\n+ 1. 🏆 {page_data[0][0]}: {page_data[0][1]} ELO ({page_data[0][2]}-{page_data[0][3]})\n```\n"
            description += f"**🥈 Top 2**\n```ini\n[ 2. 🥈 {page_data[1][0]}: {page_data[1][1]} ELO ({page_data[1][2]}-{page_data[1][3]})\n```\n"
            description += f"**🥉 Top 3**\n```css\n# 3. 🥉 {page_data[2][0]}: {page_data[2][1]} ELO ({page_data[2][2]}-{page_data[2][3]})\n```\n"
            description += "**Danh sách còn lại**\n```\n"
            for i, row in enumerate(page_data[3:], start=4):
                name, elo, wins, losses, kills = row
                description += f"{i}. {name}: {elo} ELO ({wins}-{losses})\n"
            description += "```"
        else:
            for i, row in enumerate(page_data, start=1):
                name, elo, wins, losses, kills = row
                description += f"{i}. {name}: {elo} ELO ({wins}-{losses})\n"
        
        embed.description = description
        embed.set_footer(text="▲ Tăng | ▼ Giảm")
        return embed

    @discord.ui.button(label="◀ Trước", style=discord.ButtonStyle.primary, disabled=True)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page -= 1
        await self.update_buttons()
        await interaction.response.edit_message(embed=self.get_page_content(), view=self)

    @discord.ui.button(label="🔄 Làm mới", style=discord.ButtonStyle.secondary)
    async def refresh_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

    @discord.ui.button(label="Sau ▶", style=discord.ButtonStyle.primary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page += 1
        await self.update_buttons()
        await interaction.response.edit_message(embed=self.get_page_content(), view=self)

    async def update_buttons(self):
        self.children[0].disabled = self.current_page == 0
        self.children[2].disabled = self.current_page == self.total_pages - 1

@bot.tree.command(name="rank", description="Xem bảng xếp hạng ELO đẹp như ảnh")
async def rank(interaction: discord.Interaction):
    await interaction.response.defer()
    async with aiosqlite.connect(bot.db_path) as db:
        cursor = await db.execute("SELECT name, elo, wins, losses, kills FROM players ORDER BY elo DESC")
        rows = await cursor.fetchall()
    
    if not rows:
        return await interaction.followup.send("Chưa có dữ liệu người chơi.")
    
    view = RankPaginator(rows)
    await interaction.followup.send(embed=view.get_page_content(), view=view)

@bot.tree.command(name="clan", description="Thông tin Clan fxl")
async def clan(interaction: discord.Interaction):
    async with aiosqlite.connect(bot.db_path) as db:
        cursor = await db.execute("SELECT wars_won, total_clan_elo FROM clan_stats WHERE clan_name = ?", (CLAN_NAME,))
        row = await cursor.fetchone()
    if row:
        wins, elo = row
        await interaction.response.send_message(f"**📊 fxl**\n✅ Wars Won: {wins}\n⚔️ Clan ELO: {elo}")
    else:
        await interaction.response.send_message("Chưa có dữ liệu.")

bot.run(TOKEN)