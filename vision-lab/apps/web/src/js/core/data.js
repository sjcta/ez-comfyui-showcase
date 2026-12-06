export const STORAGE_KEYS = {
  history: "visionlab.history.v1",
  settings: "visionlab.settings.v1",
  hiddenSeeds: "visionlab.hiddenSeedHistory.v1",
  providerSecret: "visionlab.providerSecret.session.v1",
  guestUsage: "visionlab.guestUsage.v1",
};

export const examples = {
  reverse:
    "日落时分的圣托里尼，白色建筑依山而建，蓝顶教堂面向地中海，温暖金色光线洒在海面与屋顶，天空被染成橙红色，远处岛屿轮廓朦胧，画面宁静、电影感、唯美。",
  optimize:
    "日落时分的圣托里尼，白色建筑依山而建，蓝顶教堂，地中海，温暖光线，宁静氛围。",
  video:
    "0-3秒：夕阳贴近海平线，镜头从白色屋顶缓慢推向蓝顶教堂；3-6秒：海面反射金色光线；6-10秒：镜头轻微上扬，远处岛屿剪影出现。",
};

export const sampleHistory = [];

export const templateLibrary = [
  {
    id: "tpl-santorini",
    title: "日落海景城市",
    category: "摄影风景",
    uses: "使用量 3.2K",
    mode: "reverse",
    style: "自然",
    motion: "适中",
    prompt: "日落时分的海边城市，白色建筑层层分布，金色阳光洒向海面，天空带橙红渐变，整体宁静、电影感。",
    image: "https://images.unsplash.com/photo-1570077188670-e3a8d69ac5ff?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-mountain",
    title: "雪山湖泊",
    category: "摄影风景",
    uses: "使用量 2.1K",
    mode: "reverse",
    style: "自然",
    motion: "轻微",
    prompt: "高海拔雪山湖泊，清晨柔光，湖面倒影清晰，远处山体层次分明，真实风光摄影。",
    image: "https://images.unsplash.com/photo-1506905925346-21bda4d32df4?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-city",
    title: "城市夜景",
    category: "建筑",
    uses: "使用量 3.9K",
    mode: "video",
    style: "电影感",
    motion: "适中",
    prompt: "夜晚城市天际线，霓虹灯倒映在雨后街道，镜头从低角度缓慢推进，保持冷暖对比。",
    image: "https://images.unsplash.com/photo-1519501025264-65ba15a82390?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-cabin",
    title: "森林小屋",
    category: "摄影风景",
    uses: "使用量 1.5K",
    mode: "video",
    style: "自然",
    motion: "轻微",
    prompt: "雨后森林小屋，窗户透出暖光，薄雾从树木间穿过，镜头轻微推进，安静治愈。",
    image: "https://images.unsplash.com/photo-1510798831971-661eb04b3739?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-cafe",
    title: "复古咖啡馆",
    category: "产品摄影",
    uses: "使用量 2.6K",
    mode: "optimize",
    style: "写实",
    motion: "轻微",
    prompt: "复古咖啡馆室内，木质家具，暖光吊灯，桌面咖啡杯，胶片感生活方式摄影。",
    image: "https://images.unsplash.com/photo-1554118811-1e0d58224f24?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-portrait",
    title: "赛博肖像",
    category: "人物",
    uses: "使用量 3.3K",
    mode: "optimize",
    style: "电影感",
    motion: "适中",
    prompt: "未来赛博人物肖像，蓝紫霓虹侧光，背景虚化，面部保留真实皮肤质感，浅景深。",
    image: "https://images.unsplash.com/photo-1520813792240-56fc4a3765a7?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-product",
    title: "极简产品图",
    category: "产品摄影",
    uses: "使用量 1.8K",
    mode: "optimize",
    style: "广告感",
    motion: "轻微",
    prompt: "极简产品摄影，单一主体置于干净台面，柔和侧光，背景低饱和，商业广告质感。",
    image: "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=320&q=80",
  },
  {
    id: "tpl-architecture",
    title: "现代建筑光影",
    category: "建筑",
    uses: "使用量 1.9K",
    mode: "reverse",
    style: "写实",
    motion: "轻微",
    prompt: "现代建筑立面，几何线条清晰，日光形成强烈明暗关系，真实建筑摄影、干净构图。",
    image: "https://images.unsplash.com/photo-1494526585095-c41746248156?auto=format&fit=crop&w=320&q=80",
  },
];

export const providerDefaults = [
  {
    id: "visionlab-vlm",
    label: "系统内置",
    status: "ready",
    type: "openai-compatible",
    baseUrl: "https://imdjj.cn:8000/v1",
    models: ["qwen38"],
    note: "Vision Lab 内置模型入口；复用已验证的模型入口与提示词策略，不依赖 ez-comfyui API、数据库或登录态。",
  },
  {
    id: "custom",
    label: "自定义 OpenAI-compatible",
    status: "manual",
    type: "openai-compatible",
    baseUrl: "",
    models: [],
    note: "在设置中填写 Base URL、Model；API Key 只保存在本次浏览器会话。",
  },
];

export const workflowDefaults = [
  {
    id: "reverse_image",
    label: "反推提示词",
    status: "ready",
    provider: "visionlab-vlm",
    output: "自然语言 / 高级 JSON / 专家 JSON",
  },
  {
    id: "optimize_prompt",
    label: "提示词优化",
    status: "ready",
    provider: "visionlab-vlm",
    output: "自然语言 / 高级 JSON / 专家 JSON",
  },
  {
    id: "write_video_script",
    label: "反推故事脚本",
    status: "ready",
    provider: "visionlab-vlm",
    output: "分镜脚本 / 高级 JSON / 专家 JSON",
  },
];

export const defaultProSettings = {
  reverse: {
    depth: "standard",
    outputs: { json: false },
  },
  optimize: {
    depth: "standard",
    outputs: { json: false },
  },
  video: {
    depth: "standard",
    outputs: { json: false },
  },
};

export const defaultSettings = {
  language: "简体中文",
  theme: "暗色模式",
  outputLanguage: "中文",
  outputFormat: "MP4",
  autosave: true,
  cacheMb: 128.3,
  providerConfigVersion: 5,
  provider: {
    id: "visionlab-vlm",
    label: "系统内置",
    type: "openai-compatible",
    baseUrl: "https://imdjj.cn:8000/v1",
    model: "qwen38",
    apiKey: "",
  },
  proSettings: defaultProSettings,
};
