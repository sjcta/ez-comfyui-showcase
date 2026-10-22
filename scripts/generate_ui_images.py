import os
import math
from PIL import Image, ImageDraw, ImageFont, ImageFilter

OUTPUT_DIR = "/Users/ai/projects/ez-comfyui-showcase/output"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 基础字体
FONT_PATH = "/System/Library/Fonts/STHeiti Medium.ttc"
FONT_LIGHT = "/System/Library/Fonts/STHeiti Light.ttc"

def get_font(size, bold=False):
    path = FONT_PATH if bold else FONT_LIGHT
    try:
        return ImageFont.truetype(path, size)
    except:
        return ImageFont.load_default()

# 绘制圆角矩形
def draw_rounded_rect(draw, bbox, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(bbox, radius=radius, fill=fill, outline=outline, width=width)

# 创建渐变背景
def create_vertical_gradient(width, height, top_color, bottom_color):
    base = Image.new('RGBA', (width, height), top_color)
    top_r, top_g, top_b = top_color[:3]
    bot_r, bot_g, bot_b = bottom_color[:3]
    for y in range(height):
        r = int(top_r + (bot_r - top_r) * (y / height))
        g = int(top_g + (bot_g - top_g) * (y / height))
        b = int(top_b + (bot_b - top_b) * (y / height))
        for x in range(width):
            base.putpixel((x, y), (r, g, b, 255))
    return base

# 快速渐变 (使用numpy优化)
import numpy as np
def fast_gradient(w, h, c1, c2):
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    for i in range(3):
        arr[:, :, i] = np.tile(np.linspace(c1[i], c2[i], h)[:, None], (1, w))
    arr[:, :, 3] = 255
    return Image.fromarray(arr, 'RGBA')

W, H = 390, 844  # iPhone 14 标准竖屏尺寸

# ================= 1. 核心局内 HUD (Gameplay HUD) =================
def render_gameplay_hud():
    img = fast_gradient(W, H, (237, 244, 251), (250, 236, 233))
    draw = ImageDraw.Draw(img)

    # 1. 场地材质
    # 中段砾石摩擦带
    gravel_y1, gravel_y2 = 230, 360
    gravel = fast_gradient(W, gravel_y2 - gravel_y1, (228, 216, 209), (219, 203, 191))
    # 给砾石加一些斜向斑纹
    g_draw = ImageDraw.Draw(gravel)
    for x in range(-100, W + 100, 16):
        g_draw.line([(x, 0), (x + 60, gravel_y2 - gravel_y1)], fill=(205, 189, 175, 120), width=3)
    img.paste(gravel, (0, gravel_y1))

    # 粗糙砾石提示卡片
    draw.rounded_rectangle([(75, 285), (315, 312)], radius=14, fill=(255, 255, 255, 220), outline=(210, 195, 180), width=1)
    f_badge = get_font(12, bold=True)
    draw.text((95, 292), "粗糙砾石带 · μ=0.42 (减速显著)", font=f_badge, fill=(100, 85, 75))

    # 左右冰墙 (防飞出围墙)
    draw.rounded_rectangle([(10, 120), (16, 420)], radius=3, fill=(160, 200, 235), outline=(255, 255, 255), width=1)
    draw.rounded_rectangle([(W - 16, 120), (W - 10, 420)], radius=3, fill=(160, 200, 235), outline=(255, 255, 255), width=1)

    # 2. 标靶同心环 (目标)
    cx, cy = W // 2, 160
    # 外环 1分 (直径 160)
    r1 = 80
    draw.ellipse([(cx - r1, cy - r1), (cx + r1, cy + r1)], fill=(210, 230, 250, 120), outline=(130, 180, 235), width=2)
    draw.text((cx - 10, cy - r1 + 6), "1分", font=get_font(11, bold=True), fill=(80, 130, 195))

    # 中环 2分 (直径 96)
    r2 = 48
    draw.ellipse([(cx - r2, cy - r2), (cx + r2, cy + r2)], fill=(180, 215, 245, 160), outline=(90, 155, 225), width=2)
    draw.text((cx - 10, cy - r2 + 6), "2分", font=get_font(11, bold=True), fill=(40, 110, 185))

    # 内环 3分 (直径 46)
    r3 = 23
    draw.ellipse([(cx - r3, cy - r3), (cx + r3, cy + r3)], fill=(255, 225, 150, 220), outline=(245, 185, 66), width=2)
    draw.text((cx - 9, cy - 8), "3分", font=get_font(12, bold=True), fill=(185, 115, 20))

    # 3. 冰团子角色 (Hero Scale 直径 32px，占 390 宽的 8.2%)
    dx, dy = W // 2, 640
    # 发射瞄准轨迹线
    # 前向晨蓝出杆线
    draw.line([(dx, dy), (dx - 15, dy - 180)], fill=(64, 126, 201, 220), width=4)
    draw.ellipse([(dx - 20, dy - 185), (dx - 10, dy - 175)], fill=(64, 126, 201, 240))
    # 拖拽后向粉色虚线
    pull_x, pull_y = dx + 10, dy + 90
    draw.line([(dx, dy), (pull_x, pull_y)], fill=(234, 122, 112, 180), width=3)
    # 力度悬浮气泡
    draw.rounded_rectangle([(pull_x + 12, pull_y - 20), (pull_x + 95, pull_y + 6)], radius=6, fill=(40, 50, 65, 230))
    draw.text((pull_x + 18, pull_y - 15), "58% 出杆力度", font=get_font(11, bold=True), fill=(255, 255, 255))

    # 绘制冰团子本体
    dr = 16
    # 投影
    draw.ellipse([(dx - dr, dy + 8), (dx + dr, dy + 18)], fill=(150, 175, 200, 90))
    # 团子球体
    draw.ellipse([(dx - dr, dy - dr), (dx + dr, dy + dr)], fill=(240, 248, 255), outline=(255, 255, 255), width=2)
    # 脸颊与微小表情
    draw.ellipse([(dx - 6, dy - 3), (dx - 3, dy)], fill=(50, 65, 80))
    draw.ellipse([(dx + 3, dy - 3), (dx + 6, dy)], fill=(50, 65, 80))
    # 晨曦粉微腮红
    draw.ellipse([(dx - 11, dy + 1), (dx - 7, dy + 5)], fill=(250, 180, 180, 150))
    draw.ellipse([(dx + 7, dy + 1), (dx + 11, dy + 5)], fill=(250, 180, 180, 150))
    # 小冰晶帽子
    draw.polygon([(dx, dy - dr - 7), (dx - 5, dy - dr + 2), (dx + 5, dy - dr + 2)], fill=(120, 180, 245))

    # 4. 顶部状态栏 HUD
    # 暂停键
    draw.ellipse([(20, 48), (56, 84)], fill=(255, 255, 255, 220), outline=(230, 235, 245), width=1)
    draw.text((32, 57), "⏸", font=get_font(15, bold=True), fill=(90, 105, 125))

    # 关卡信息中心卡
    draw.rounded_rectangle([(100, 48), (290, 84)], radius=18, fill=(255, 255, 255, 220), outline=(230, 235, 245), width=1)
    draw.text((120, 54), "第1境 · 雪山", font=get_font(12, bold=True), fill=(60, 110, 190))
    draw.text((205, 54), "关卡 3/6", font=get_font(12, bold=True), fill=(90, 105, 125))
    draw.text((130, 69), "Seed: S1-A7K3F 📋", font=get_font(10), fill=(140, 155, 175))

    # 分数胶囊
    draw.rounded_rectangle([(305, 48), (370, 84)], radius=18, fill=(255, 255, 255, 220), outline=(230, 235, 245), width=1)
    draw.text((315, 54), "★ 0/3", font=get_font(12, bold=True), fill=(230, 160, 30))
    draw.text((315, 69), "累计:6分", font=get_font(10), fill=(120, 135, 155))

    # 5. 底部 HUD
    draw.rounded_rectangle([(20, H - 90), (W - 20, H - 35)], radius=20, fill=(255, 255, 255, 230), outline=(230, 235, 245), width=1)
    draw.text((38, H - 76), "当前杆数", font=get_font(12, bold=True), fill=(100, 115, 135))
    # 杆数指示徽章
    draw.ellipse([(95, H - 77), (115, H - 57)], fill=(64, 126, 201))
    draw.text((102, H - 74), "1", font=get_font(11, bold=True), fill=(255, 255, 255))
    draw.ellipse([(125, H - 77), (145, H - 57)], fill=(225, 232, 240))
    draw.text((132, H - 74), "2", font=get_font(11, bold=True), fill=(150, 165, 185))

    draw.text((195, H - 73), "单指反向拖拽 · 松手出杆", font=get_font(12), fill=(120, 135, 155))

    return img

# ================= 2. 结算页 (World Result) =================
def render_settlement_view():
    img = fast_gradient(W, H, (235, 242, 250), (250, 230, 228))
    # 叠加毛玻璃半透遮罩
    overlay = Image.new('RGBA', (W, H), (20, 30, 45, 110))
    img.paste(overlay, (0, 0), overlay)
    draw = ImageDraw.Draw(img)

    # 居中大卡片
    card_x1, card_y1, card_x2, card_y2 = 24, 110, W - 24, H - 110
    draw.rounded_rectangle([(card_x1, card_y1), (card_x2, card_y2)], radius=28, fill=(255, 255, 255, 245), outline=(255, 255, 255), width=2)

    # 卡片顶部高光图标
    icx = W // 2
    draw.ellipse([(icx - 30, card_y1 + 25), (icx + 30, card_y1 + 85)], fill=(255, 242, 210), outline=(245, 190, 60), width=2)
    draw.text((icx - 14, card_y1 + 38), "✦", font=get_font(28, bold=True), fill=(225, 150, 20))

    # 标题
    draw.text((icx - 90, card_y1 + 100), "世界挑战完成 · 雪山", font=get_font(18, bold=True), fill=(35, 50, 70))
    draw.text((icx - 70, card_y1 + 128), "Seed: S1-A7K3F-v12", font=get_font(12), fill=(120, 135, 155))

    # 百分比与总分
    draw.rounded_rectangle([(card_x1 + 20, card_y1 + 155), (card_x2 - 20, card_y1 + 225)], radius=18, fill=(245, 250, 255), outline=(215, 232, 250), width=1)
    draw.text((card_x1 + 38, card_y1 + 172), "88.9%", font=get_font(28, bold=True), fill=(40, 110, 210))
    draw.text((card_x1 + 145, card_y1 + 170), "刷新历史最佳！(前次 72.2%)", font=get_font(11, bold=True), fill=(230, 95, 80))
    draw.text((card_x1 + 145, card_y1 + 192), "世界总分: 16 / 18 分 (总杆数: 8杆)", font=get_font(11), fill=(100, 115, 135))

    # 6关分项明细
    draw.text((card_x1 + 25, card_y1 + 245), "六关小结明细", font=get_font(13, bold=True), fill=(60, 75, 95))
    levels = [
        ("L1 识别", "3分", "1杆"), ("L2 对比", "3分", "1杆"), ("L3 组合", "2分", "2杆"),
        ("L4 取舍", "3分", "1杆"), ("L5 道具", "2分", "2杆"), ("L6 终章", "3分", "1杆")
    ]
    for i, (name, sc, shots) in enumerate(levels):
        col = i % 3
        row = i // 3
        bx = card_x1 + 20 + col * 102
        by = card_y1 + 270 + row * 45
        draw.rounded_rectangle([(bx, by), (bx + 94, by + 38)], radius=10, fill=(248, 250, 252), outline=(225, 232, 240), width=1)
        draw.text((bx + 8, by + 6), name, font=get_font(10), fill=(110, 125, 145))
        draw.text((bx + 8, by + 20), f"★ {sc} ({shots})", font=get_font(11, bold=True), fill=(215, 145, 20) if sc=="3分" else (60, 110, 190))

    # 奖励结算
    draw.text((card_x1 + 25, card_y1 + 375), "探索与印记收获", font=get_font(13, bold=True), fill=(60, 75, 95))
    draw.rounded_rectangle([(card_x1 + 20, card_y1 + 398), (card_x2 - 20, card_y1 + 450)], radius=14, fill=(255, 250, 240), outline=(250, 230, 190), width=1)
    draw.text((card_x1 + 32, card_y1 + 408), "❄ 雪花货币: +180 颗 (首通加成)", font=get_font(12, bold=True), fill=(190, 120, 20))
    draw.text((card_x1 + 32, card_y1 + 428), "✦ 获赠印记: 【初凝之印】 · 戈壁世界已解锁！", font=get_font(11), fill=(100, 115, 135))

    # 按钮栏
    btn_y = card_y2 - 110
    # 复制世界码
    draw.rounded_rectangle([(card_x1 + 20, btn_y), (card_x2 - 20, btn_y + 42)], radius=14, fill=(235, 242, 252), outline=(190, 215, 245), width=1)
    draw.text((card_x1 + 65, btn_y + 12), "📋 复制世界码 · 分享好友挑战", font=get_font(13, bold=True), fill=(40, 100, 190))

    # 下一关大按钮
    draw.rounded_rectangle([(card_x1 + 20, btn_y + 50), (card_x2 - 20, btn_y + 94)], radius=14, fill=(245, 145, 135), outline=(235, 125, 115), width=1)
    draw.text((card_x1 + 95, btn_y + 63), "前往第 2 境 · 戈壁 ➔", font=get_font(14, bold=True), fill=(255, 255, 255))

    return img

# ================= 3. 角色装扮试衣间 (Wardrobe) =================
def render_wardrobe_view():
    img = fast_gradient(W, H, (240, 246, 252), (252, 238, 235))
    draw = ImageDraw.Draw(img)

    # 顶部导航
    draw.ellipse([(20, 48), (56, 84)], fill=(255, 255, 255, 220), outline=(230, 235, 245), width=1)
    draw.text((32, 57), "‹", font=get_font(20, bold=True), fill=(90, 105, 125))
    draw.text((W // 2 - 45, 57), "冰团子衣橱", font=get_font(17, bold=True), fill=(35, 50, 70))
    draw.text((W - 85, 60), "❄ 480 颗", font=get_font(12, bold=True), fill=(210, 140, 25))

    # 团子大预览舞台 (Hero Preview)
    draw.ellipse([(W // 2 - 90, 110), (W // 2 + 90, 290)], fill=(255, 255, 255, 180), outline=(215, 230, 245), width=2)
    # 团子投影
    draw.ellipse([(W // 2 - 45, 250), (W // 2 + 45, 275)], fill=(170, 195, 220, 80))
    # 大团子
    draw.ellipse([(W // 2 - 50, 160), (W // 2 + 50, 260)], fill=(245, 250, 255), outline=(255, 255, 255), width=3)
    # 腮红与表情
    draw.ellipse([(W // 2 - 20, 205), (W // 2 - 12, 213)], fill=(45, 60, 75))
    draw.ellipse([(W // 2 + 12, 205), (W // 2 + 20, 213)], fill=(45, 60, 75))
    draw.ellipse([(W // 2 - 32, 215), (W // 2 - 22, 222)], fill=(255, 185, 185, 160))
    draw.ellipse([(W // 2 + 22, 215), (W // 2 + 32, 222)], fill=(255, 185, 185, 160))
    # 戴着红绒球帽子
    draw.ellipse([(W // 2 - 15, 125), (W // 2 + 15, 155)], fill=(240, 90, 85))
    draw.ellipse([(W // 2 - 6, 115), (W // 2 + 6, 127)], fill=(255, 255, 255))

    # 名字与改名
    draw.text((W // 2 - 40, 305), "团团 [✏ 改名]", font=get_font(14, bold=True), fill=(60, 75, 95))
    
    # 公平性保障标签 (设计铁律4)
    draw.rounded_rectangle([(35, 335), (W - 35, 368)], radius=16, fill=(235, 245, 235), outline=(180, 220, 185), width=1)
    draw.text((50, 344), "🛡 物理公平性认证：装扮严禁带来任何摩擦/得分加成", font=get_font(11, bold=True), fill=(40, 120, 60))

    # 装扮部位 Tab 栏
    tabs = ["帽子", "表情", "皮肤", "拖尾"]
    for i, tab in enumerate(tabs):
        tx = 25 + i * 88
        active = (i == 0)
        draw.rounded_rectangle([(tx, 385), (tx + 80, 420)], radius=12, fill=(64, 126, 201) if active else (255, 255, 255, 200), outline=(64, 126, 201) if active else (225, 232, 240), width=1)
        draw.text((tx + 26, 395), tab, font=get_font(13, bold=True), fill=(255, 255, 255) if active else (90, 105, 125))

    # 装扮列表网格 (2列)
    items = [
        ("红绒球帽", "已装备", (255, 245, 245), (240, 90, 85), True),
        ("小冰晶帽", "切换", (245, 250, 255), (80, 140, 220), False),
        ("叶片帽", "400 ❄", (245, 255, 245), (60, 150, 80), False),
        ("护目镜", "🔒第3境解锁", (245, 245, 245), (140, 140, 140), False)
    ]
    for i, (iname, stat, bg, col, is_eq) in enumerate(items):
        col_idx = i % 2
        row_idx = i // 2
        ix = 25 + col_idx * 175
        iy = 435 + row_idx * 115
        draw.rounded_rectangle([(ix, iy), (ix + 165, iy + 105)], radius=16, fill=bg, outline=(215, 228, 240), width=1)
        draw.text((ix + 16, iy + 16), iname, font=get_font(13, bold=True), fill=(45, 60, 80))
        draw.text((ix + 16, iy + 40), "高度 ≤ 0.4R", font=get_font(11), fill=(130, 145, 165))
        # 操作标签
        draw.rounded_rectangle([(ix + 16, iy + 65), (ix + 145, iy + 92)], radius=8, fill=col)
        draw.text((ix + 50, iy + 71), stat, font=get_font(11, bold=True), fill=(255, 255, 255))

    # 底部提示
    draw.text((45, H - 75), "装扮只改变外观展示，同一个 Seed 挑战保持完全公平", font=get_font(11), fill=(140, 155, 175))

    return img

# ================= 4. 暂停与损益提示弹窗 (Pause Modal) =================
def render_pause_view():
    img = fast_gradient(W, H, (237, 244, 251), (250, 236, 233))
    overlay = Image.new('RGBA', (W, H), (20, 30, 45, 120))
    img.paste(overlay, (0, 0), overlay)
    draw = ImageDraw.Draw(img)

    # 居中弹窗
    mx1, my1, mx2, my2 = 35, 220, W - 35, 630
    draw.rounded_rectangle([(mx1, my1), (mx2, my2)], radius=24, fill=(255, 255, 255, 250), outline=(255, 255, 255), width=2)

    cx = W // 2
    draw.text((cx - 36, my1 + 25), "游戏暂停", font=get_font(18, bold=True), fill=(35, 50, 70))
    draw.text((cx - 65, my1 + 54), "第 1 境 · 雪山 (关卡 3/6)", font=get_font(12), fill=(120, 135, 155))

    # 当前进度损益明细
    draw.rounded_rectangle([(mx1 + 20, my1 + 80), (mx2 - 20, my1 + 155)], radius=14, fill=(245, 248, 252), outline=(225, 232, 242), width=1)
    draw.text((mx1 + 32, my1 + 92), "本关已用杆数: 1 杆 (最多2杆)", font=get_font(12), fill=(80, 95, 115))
    draw.text((mx1 + 32, my1 + 112), "当前本关得分: 0 分 (未进环)", font=get_font(12), fill=(80, 95, 115))
    draw.text((mx1 + 32, my1 + 132), "世界累计得分: 6 分 / 满分18分", font=get_font(12, bold=True), fill=(64, 126, 201))

    # 按钮栏 (带严格损益说明，符合铁律5)
    by = my1 + 175
    # 1. 继续游戏
    draw.rounded_rectangle([(mx1 + 20, by), (mx2 - 20, by + 46)], radius=14, fill=(64, 126, 201))
    draw.text((cx - 32, by + 14), "继续游戏", font=get_font(14, bold=True), fill=(255, 255, 255))

    # 2. 重开本关
    by += 55
    draw.rounded_rectangle([(mx1 + 20, by), (mx2 - 20, by + 46)], radius=14, fill=(245, 247, 250), outline=(215, 225, 238), width=1)
    draw.text((cx - 75, by + 9), "↺ 重开本关 (第3关)", font=get_font(13, bold=True), fill=(60, 75, 95))
    draw.text((cx - 65, by + 28), "注意：本关当前进度将清零", font=get_font(10), fill=(140, 155, 175))

    # 3. 放弃并返回地图
    by += 55
    draw.rounded_rectangle([(mx1 + 20, by), (mx2 - 20, by + 46)], radius=14, fill=(255, 245, 245), outline=(245, 205, 205), width=1)
    draw.text((cx - 85, by + 9), "⌂ 退出世界并返回地图", font=get_font(13, bold=True), fill=(225, 75, 65))
    draw.text((cx - 78, by + 28), "警示：将失去本轮未结算总分", font=get_font(10), fill=(220, 100, 95))

    return img

# ================= 5. 生成 4 联画总览设计图 =================
def render_showcase(imgs):
    gap = 30
    header_h = 100
    footer_h = 60
    total_w = gap + (W + gap) * 4
    total_h = H + header_h + footer_h

    showcase = fast_gradient(total_w, total_h, (28, 35, 46), (18, 23, 30))
    s_draw = ImageDraw.Draw(showcase)

    # 大标题
    s_draw.text((gap + 10, 25), "《冰团子》全流程核心界面开发设计规范与视觉原型", font=get_font(26, bold=True), fill=(245, 250, 255))
    s_draw.text((gap + 12, 62), "版本：v12.2 基线规范 · 蓝粉晨光治愈基调 · 390px 竖屏基准 · 零遮挡与公平性铁律执行", font=get_font(13), fill=(160, 175, 195))

    titles = [
        "1. 核心局内 HUD & 瞄准视口",
        "2. 六关世界包结算与印记",
        "3. 角色装扮与公平性认证",
        "4. 暂停与状态损益明确提示"
    ]

    for i, (sub_img, title) in enumerate(zip(imgs, titles)):
        x = gap + i * (W + gap)
        y = header_h
        # 绘制手机外壳光晕与阴影
        s_draw.rounded_rectangle([(x - 6, y - 6), (x + W + 6, y + H + 6)], radius=32, fill=(45, 55, 72))
        showcase.paste(sub_img, (x, y))
        # 屏幕下方标注
        s_draw.text((x + 20, y + H + 18), title, font=get_font(14, bold=True), fill=(220, 235, 250))

    return showcase

# 依次渲染保存
print("Rendering Gameplay HUD...")
img_hud = render_gameplay_hud()
img_hud.save(f"{OUTPUT_DIR}/dango_hud_gameplay.png")

print("Rendering World Settlement...")
img_res = render_settlement_view()
img_res.save(f"{OUTPUT_DIR}/dango_world_settlement.png")

print("Rendering Wardrobe...")
img_ward = render_wardrobe_view()
img_ward.save(f"{OUTPUT_DIR}/dango_wardrobe_cosmetics.png")

print("Rendering Pause Modal...")
img_pause = render_pause_view()
img_pause.save(f"{OUTPUT_DIR}/dango_pause_modal.png")

print("Rendering Showcase Composite...")
showcase = render_showcase([img_hud, img_res, img_ward, img_pause])
showcase.save(f"{OUTPUT_DIR}/dango_ui_design_showcase.png")

print("All images generated successfully!")
