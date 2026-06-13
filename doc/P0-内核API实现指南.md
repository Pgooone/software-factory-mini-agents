# P0 内核 API 实现指南（CodingAgentSession 落地依据）

> 2026-06-13 · ultracode 8-Agent 并行调研（7 区域 + 一致性综合），全部以 `node_modules/@earendil-works/pi-coding-agent@0.78.0` 与 pi-ai 真实 `.d.ts/.js` 为准。供顺序实现 `codingSession.ts` 用。

## 决策（B1–B5 + 关键接法，2026-06-13 据调研定案）
- **B1 `noTools: 'builtin'`**（**不是 `'all'`**）：`'all'` 会令 allowedToolNames=空集，把我们的 8 个 customTools 一并 filter 掉 → 零工具（agent-session.js:1818/1826）；`'builtin'` 才禁内置 read/bash/edit/write 而保留自定义工具。
- **B2 整轮末**：`await session.prompt()` 返回后发 `message.end` + `finally` 恢复 tools；**废弃** `agent_end`-restore/pendingRestore（spike 已证一轮 N+1 个 agent_end）。
- **B3 systemPrompt 每轮覆写**：内核无运行期 setter（prompt() 每轮重置回 _baseSystemPrompt，agent-session.js:810-816）。注册一个 `before_agent_start` extension，闭包持「本轮 override」返回 `{systemPrompt}`（轮后自动失效）。
- **B4 thinkingLevel**：**省略**（`'off'` 类型非法，ThinkingLevel 不含 off）；关思考靠模型侧。
- **B5 buildModel**：用 `getModel('deepseek','deepseek-v4-pro')` 取内置（自带正确 `compat`/`thinkingLevelMap`/`reasoning`）再按 env 覆盖 `baseUrl`/`id`；不再手写漏 compat 的 Model。
- **每轮禁工具**：`session.agent.state.tools = []` + `finally` 恢复（**不用** `setActiveToolsByName`，它会顺带重置 systemPrompt）。
- **API key**：`authStorage.setRuntimeApiKey('deepseek', LLM_API_KEY)`（仅内存 Map，不落盘/不打日志）；**不再**向内核传 streamFn/getApiKey。
- **HITL/pathGuard**：经 extension `pi.on('tool_call')` 返回 `{block,reason}`（**不**直接赋 agent.beforeToolCall，内核会接管覆盖）。
- **纯内存装配**：`AuthStorage.inMemory()` + `ModelRegistry.inMemory(authStorage)` + `SessionManager.inMemory(cwd)`，避免读写 ~/.pi。
- **extension 注入唯一路径**：`new DefaultResourceLoader({extensionFactories:[...]})` + `await loader.reload()` 再 `createAgentSession({resourceLoader})`（CreateAgentSessionOptions 无 extensionFactories 字段）。

## 一致性综合

### 推荐 createAgentSession options 定案
"createAgentSession options 推荐定案（全部字段对真实 sdk.d.ts:11-57 核对，仅出现真实存在的键）：\n\n```ts\nconst PROJECT = join(process.cwd(), 'project');\nconst AGENT_DIR = join(PROJECT, '.pi');\n\n// 1) 鉴权：内存 AuthStorage + 运行期注入 deepseek key（铁律#key 仅内存）\nconst authStorage = AuthStorage.inMemory();\nauthStorage.setRuntimeApiKey('deepseek', getApiKey()); // 必须！否则 prompt() 预检 hasConfiguredAuth 抛 No API key（agent-session.js:755）\nconst modelRegistry = ModelRegistry.inMemory(authStorage);\n\n// 2) model：按值直传（不入注册表）。B5 未定前先用现有 buildModel()，建议改 getModel('deepseek','deepseek-v4-pro') 后覆盖 baseUrl/id 以带正确 compat/thinkingLevelMap。\nconst model = buildModel();\n\n// 3) resourceLoader：承载技能发现 + systemPrompt（systemPrompt 不是 options 字段）\nconst resourceLoader = new DefaultResourceLoader({\n  cwd: PROJECT,\n  agentDir: AGENT_DIR,\n  systemPrompt: readSystemMd(),          // 替代旧 readProject('SYSTEM.md')\n  extensionFactories: [ makeHooksFactory(deps) ], // 唯一能注入内联 extension 的路径！装 pathGuard/HITL(tool_call)+audit(tool_result)+compaction(context)+systemPrompt 覆写(before_agent_start)\n  // noExtensions 不设（要 extensionFactories 生效）；按需 noThemes/noPromptTemplates\n});\nawait resourceLoader.reload();           // 必须！构造不做 IO，漏掉则技能/systemPrompt/extension 全空\n\n// 4) 装配\nconst { session } = await createAgentSession({\n  cwd: PROJECT,\n  agentDir: AGENT_DIR,                    // 必须显式给 project/.pi，否则默认落 ~/.pi/agent\n  model,\n  authStorage,\n  modelRegistry,\n  resourceLoader,\n  sessionManager: SessionManager.inMemory(PROJECT),\n  noTools: 'builtin',                    // 【关键定案】不是 'all'！'all' 会连 customTools 一起 filter 掉（isAllowedTool, agent-session.js:1818/1826）。'builtin' 才让 8 个自定义工具自动激活、且内置 read/bash/edit/write 不上桌\n  customTools: allTools,                 // AgentTool<any>[] 零改造可赋；fileWriteTool.name=='write' 覆盖内置 write\n  // thinkingLevel: 省略（B4：'off' 是非法输入会 TS 报错；关思考靠 model.reasoning=false 或 thinkingLevelMap）\n  // ❌ 不传 streamFn/getApiKey（SDK 自装 sdk.js:201-219）\n  // ❌ 不传 excludeTools:['write']（会按 name 把自定义 write 也删掉）\n  // ❌ 不传 continueSession（sdk.d.ts JSDoc 示例有但接口无此字段，会 TS 报错）\n  // ❌ 不传 extensionFactories（顶层无此字段，必须经 resourceLoader）\n});\n```\n\n关键定案要点：\n- noTools='builtin'（非 'all'）——这是工具能否用起来的硬约束，已源码裁决。\n- key 走 authStorage.setRuntimeApiKey('deepseek',...)，不靠 env（内核认 DEEPSEEK_API_KEY，项目用 LLM_API_KEY，对不上）。\n- 四钩子 + systemPrompt 覆写全经 extensionFactories→DefaultResourceLoader 注入（唯一内联路径），HITL 走 pi.on('tool_call') 返回 {block,reason}，不再直接赋 agent.beforeToolCall。\n- thinkingLevel 省略，'off' 不可作输入。\n- 控制流配套（非 options 但同属定案）：run*/post* 改为 await session.prompt() 返回后发 message.end + finally 恢复 tools（废弃 agent_end-restore）；systemPrompt 每轮覆写经 before_agent_start extension + 闭包持本轮值。"

### 跨区域一致性核对（已核源）
- [自洽·已核源] 模型装配↔鉴权链↔事件流三区吻合：buildModel() provider="deepseek" 按值传 options.model（sdk.js:108 let model=options.model）→ SDK 自装 streamFn（sdk.js:201-219 内部 modelRegistry.getApiKeyAndHeaders→streamSimple）→ getApiKeyAndHeaders 用 model.provider 查 key（model-registry.js:572 getApiKey(model.provider,{includeFallback:false}))→ AuthStorage.setRuntimeApiKey("deepseek",key) 命中 runtimeOverrides（auth-storage.js:172-174 仅 Map.set；hasAuth:273-274 与 getApiKey:382-385 双满足）。provider 字符串三处一致，buildModel() 现有 provider 已是 'deepseek'。结论：不再向内核传 streamFn/getApiKey，key 改走 setRuntimeApiKey。
- [自洽·已核源] 钩子注册时机↔HITL 注入点↔事件映射一致：_installAgentToolHooks（agent-session.js:177-221）在构造期就把 inner agent.beforeToolCall/afterToolCall 接管转发给 extension runner 的 tool_call/tool_result。故 HITL/pathGuard 必须走 extension pi.on("tool_call")（extensions/types.d.ts:798/795 确认 on("tool_call")/on("context") 签名存在）返回 {block,reason}，不能直接赋值 agent.beforeToolCall（会冲突/被覆盖）。区域2/3/4 一致。
- [自洽·已核源] extension 注入路径唯一：CreateAgentSessionOptions 无 extensionFactories（sdk.d.ts:11-57 全字段已读），必须经 new DefaultResourceLoader({extensionFactories:[...]}）（resource-loader.d.ts:65 + .js:131/606 确认字段与消费）+ await reload() 再传 createAgentSession({resourceLoader})。区域3/7 一致。
- [自洽·已核源] systemPrompt 来源一致：来自 resourceLoader（DefaultResourceLoaderOptions.systemPrompt:16 / appendSystemPrompt:17 / systemPromptOverride:51），非 options 字段；运行期改写须走 before_agent_start extension 返回 {systemPrompt}（每轮 prompt() 末尾 agent-session.js:795 emitBeforeAgentStart，810-816 无 override 则重置回 _baseSystemPrompt）。区域5/7 一致。
- [自洽·已核源] 每轮禁工具方案与会话状态可写性一致：prompt() 全程不写 state.tools（agent-session.js:700-826 已通读，无 state.tools 赋值），且 AgentState set tools 可写（pi-agent-core types.d.ts:286）、session.agent 为 public readonly。故‘写 state.tools=[]+轮末恢复’对 tools 可靠；但官方 setActiveToolsByName 会顺带 _rebuildSystemPrompt 重置 systemPrompt（agent-session.js:554-555），与覆写冲突——二者不可混用，区域5/7 都已正确标注。
- [已核源·裁决] thinkingLevel 'off' 输入非法但内核内部用 'off'：ThinkingLevel（pi-ai types.d.ts:12）=minimal|low|medium|high|xhigh 不含 off；ModelThinkingLevel:13 才含 off。options.thinkingLevel?:ThinkingLevel（sdk.d.ts:23）。而 sdk.js:151 在 model 缺失时内部 thinkingLevel='off'，:154 否则 clampThinkingLevel。证明 'off' 是合法内部态、非合法外部输入。区域1/7 usageSketch 写 thinkingLevel:'off' 会 TS 报错——需裁决（见 blockers B）。
- [已核源·裁决] noTools 取值区域2与区域7冲突，区域2 对：isAllowedTool（agent-session.js:1818）=(!allowed||allowed.has(name))&&!excluded?.has(name)。noTools:'all'→allowed=new Set([])（空但 truthy）→ 对所有名 has 为 false → 行1826/1828 把 custom+builtin 全部 filter 掉 → customTools 被一并剔除，零工具。noTools:'builtin'→allowed=undefined→!allowed 为真→custom 全通过并经 1881-1887 自动激活。结论：与 customTools 搭配必须用 noTools:'builtin'，区域7 的 noTools:'all' 会误删业务工具。
- [已核源·裁决] message.end/tools 恢复不能挂 agent_end：turn-boundary.spike.test.ts:40-49 实测一次 prompt()+continue* 发 N+1 个 agent_end；willRetry（agent-session.js:302-314）仅判错误重试、无法区分中间 continue 与真整轮末。当前 agent.ts:163-171 把 message.end+pendingRestore 挂 agent_end 仅因 pi-agent-core 裸 Agent 一 prompt() 仅一 agent_end。迁新内核此前提失效。裁决：改为 await session.prompt() 返回后发 message.end + finally 恢复 tools，废弃 pendingRestore/agent_end-restore（区域4 对，区域5 的 WS agent_end-restore 是 bug）。
- [已核源·澄清] 结构化回流‘变了’措辞不准：grep 全仓 setStructured 无任何调用方（agent.ts:347 声明，:228-231 读 lastStructured，恒为 null→runStructure 恒走 {_raw:lastText}）。当前根本没有工作的工具→setStructured 回填链。ExtensionContext 仅 ReadonlySessionManager 无 AgentSession 句柄（extensions/types.d.ts:215）。结论：闭包 ref 方案是正确设计，但属补全未接通的桩、非迁移回归。
- [已核源] customTools=allTools 类型可赋：allTools 为 AgentTool<any>[]（tools/index.ts:13，8 个工具确认），AgentTool 必填 name/label/description/parameters/execute 与 ToolDefinition 一致；fileWriteTool.name=='write' 经 Map.set 同名覆盖内置 write（agent-session.js:1836-1841）。execute 少参(2参)赋多参(5参)靠 TS 结构兼容通过。区域2 结论成立。
- [已核源] codingSession.ts 现状是脚手架且 opts 形态错：src/kernel/codingSession.ts:21-26 声明的最小接口 opts 用 tools?:unknown[]，与真实 CreateAgentSessionOptions 不符（真实是 customTools:ToolDefinition[]；tools 是 string[] 白名单）。buildCodingAgent 当前仅探测依赖即 return new AgentSession(id)（core 底座），未真正 createAgentSession。落地需整体重写该文件。
- [已核源] PromptOptions 无 tools/systemPrompt 字段（agent-session.d.ts:124-135 仅 expandPromptTemplates/images/streamingBehavior/source/preflightResult 五项）。不能经 prompt(text,{tools,systemPrompt}) 覆写。区域5/7 一致。
- [已核源] 流式中再调 prompt 必须带 streamingBehavior：agent-session.js:736-738 isStreaming 且无 streamingBehavior 即 throw 'Agent is already processing'。当前 post()/postGenerate 是 void prompt(...)（agent.ts:263-264），迁移后 WS 并发场景需补 streamingBehavior:'followUp' 或确保串行。
- [已核源] 内核 prompt() 对 '/' 开头文本先尝试 extension command（agent-session.js:707-713 _tryExecuteExtensionCommand，命中即 return 不发 LLM），且默认 expandPromptTemplates=true 会跑 _expandSkillCommand+expandPromptTemplate（:730-733）。现有 expandCommand(`/${kind}\n…`) 与内核自带展开可能双重/冲突——区域5 openQuestion 属实，实现期需验证 /structure /crd 等不被内核当 command 拦截。

### blockers（B=需先决策已定案 / I=实现期再定）
- [需先决策·B1] noTools 取值定案（区域2 vs 区域7 直接冲突，且决定工具是否可用）：必须用 noTools:'builtin' 而非 'all'。源码铁证 isAllowedTool（agent-session.js:1818）+ noTools:'all'→allowedToolNames=Set([]) 会把 customTools 一并 filter 掉（:1826/1828）导致零工具；只有 noTools:'builtin'（allowedToolNames=undefined）才让 8 个自定义工具经 :1881-1887 自动激活。此项不先定，写出来的会话要么无工具、要么内置 read/bash/edit 越权写盘（与 pathGuard 受保护路径铁律冲突）。
- [需先决策·B2] message.end 与轮末恢复的触发点（影响 SSE 六/七事件契约 + 整套 post*/run* 控制流）：必须改为 await session.prompt() 返回后发 message.end 并 finally 恢复 tools，废弃区域5 的 agent_end-restore/pendingRestore。源码铁证 spike 测试 N+1 agent_end + willRetry 不能作 once 守卫。这会改变 WS 路径设计：post*/postGenerate 从 'void prompt + agent_end 异步恢复' 改为 'await prompt + finally 恢复'。属架构级决策，必须先定。
- [需先决策·B3] systemPrompt 每轮临时覆写的落地机制（迁移最大语义缺口，5 个方法 runStructure/runRequirement/postGenerate/postEdit/runBeautify 全依赖它）：内核无运行期 systemPrompt setter，prompt() 每轮把它重置回 _baseSystemPrompt（agent-session.js:810-816）。两条候选路：①注册一个 before_agent_start extension + 闭包持本轮 override 值（返回 {systemPrompt}，类型 BeforeAgentStartEventResult，extensions/types.d.ts:737-741，天然轮后失效）；②每种人设重建会话/改 DefaultResourceLoader.systemPrompt+session.reload()（重，reload 副作用未核）。推荐①。必须先定方案，否则照搬 agent.ts 的 state.systemPrompt=override 对新内核完全无效。
- [需先决策·B4] thinkingLevel 如何表达‘关思考’（区域1/7 写的 'off' 会 TS 编译失败）：options.thinkingLevel?:ThinkingLevel 不含 'off'（sdk.d.ts:23 + pi-ai types.d.ts:12）。决策：省略 thinkingLevel（默认走 medium，但需 buildModel() 补正确 thinkingLevelMap），或保持 buildModel() reasoning:false 靠模型侧关思考。需与 B5（是否补 compat/reasoning/thinkingLevelMap）一并定。
- [需先决策·B5] buildModel() 是否补 compat/reasoning/thinkingLevelMap（影响走自定义 LLM_BASE_URL 时思考参数格式正确性）：现 model.ts:20-33 手写 DeepSeek Model 漏 reasoning（写死 false）、compat、thinkingLevelMap。官方 baseUrl 靠 URL 自动探测尚可，但走非官方 LLM_BASE_URL 时 thinkingFormat 会落默认 'openai' 而非 'deepseek'。候选：getModel('deepseek','deepseek-v4-pro')（models.generated.js:3613 确认存在，自带 compat={requiresReasoningContentOnAssistantMessages:true,thinkingFormat:'deepseek'}）取内置后覆盖 baseUrl/id。需定是否切 getModel 路线。
- [实现期再定·I1] redact 是否就地 mutate event.input（改变工具真实入参）还是仅作 HITL/审计预览副本：tool_call 改实参须就地 mutate event.input（extensions/types.d.ts:624-630），现 redact 是纯函数返回新对象。当前现实仅用于预览（无真脱敏入参），保持现状即可，要真脱敏喂工具才需 Object.assign 回 event.input。属产品语义、可实现期定。
- [实现期再定·I2] 结构化结果闭包 ref 的具体接线（emit_structure 工具 / parseMaterial details → runStructure 读取）：当前 setStructured 链本就未接通（lastStructured 恒 null），非回归。落地时在 buildCustomTools 外层持 {value:null}，工具 execute 写它、runStructure 读它即可。属实现细节。
- [实现期再定·I3] expandCommand 与内核自带 expandPromptTemplate 的双重展开/命令拦截：prompt() 对 '/' 开头先 _tryExecuteExtensionCommand（agent-session.js:707-713）。需在集成测试确认 /structure /crd 等不被当 extension command 拦截、且不双重展开模板。可在联调期验证，必要时对内部驱动改用 options.expandPromptTemplates:false + 自行展开。
- [实现期再定·I4] SessionManager 选型（inMemory vs create）与会话历史累积语义、dispose 钩子补位：AgentManager 用 Map 持会话但无销毁钩子，迁移需在替换/reload 处补 oldSession.dispose()（agent-session.d.ts:256）防监听泄漏。SessionManager.inMemory(cwd) 进程内 state.messages 仍累积，满足多轮。属装配细节。
- [实现期再定·I5] interrupt() 改 await session.abort()：现 interrupt=this.agent.abort() 同步（agent.ts:365-367），内核 session.abort() 是 async（agent-session.d.ts:402）。需 await，否则中止未完成即返回。一行改动，实现期处理。
- [实现期再定·I6] /v1/skills 字段映射（pi.Skill filePath/baseDir → 现有 path/source；pi 无 body）+ 技能发现规则更宽松（pi 会加载技能根直接 .md 子文件并递归找 SKILL.md，比现有单层多）。保持对外契约需显式映射；发现数量可能变化，回归对比注意。属实现细节。

## 七区域调研详情

### 模型装配（Model + ModelRegistry + AuthStorage 装配 createAgentSession，指向 DeepSeek/OpenAI 兼容，运行期 API key 仅注入内存）

**关键 API 事实**
- createAgentSession 的入参就是 CreateAgentSessionOptions（pi-coding-agent/dist/core/sdk.d.ts:11-57、108）。本调研三件套字段均为可选：model?: Model<any>（:21）、authStorage?: AuthStorage（:17，缺省 AuthStorage.create(agentDir/auth.json)）、modelRegistry?: ModelRegistry（:19，缺省 ModelRegistry.create(authStorage, agentDir/models.json)）。返回 Promise<CreateAgentSessionResult> = { session, extensionsResult, modelFallbackMessage? }（:58-66）。
- Model<TApi> 的精确字段（pi-ai/dist/types.d.ts:478-502）：id, name, api(TApi), provider(Provider), baseUrl(string, 必填), reasoning(boolean), thinkingLevelMap?(ThinkingLevelMap), input(('text'|'image')[]), cost{input,output,cacheRead,cacheWrite}, contextWindow, maxTokens, headers?, compat?。compat 仅当 TApi='openai-completions' 时为 OpenAICompletionsCompat（条件类型 :501）。
- OpenAICompletionsCompat（types.d.ts:315-350）DeepSeek 相关键：thinkingFormat?: 'openai'|'openrouter'|'deepseek'|...（:335，DeepSeek 用 'deepseek'）；requiresReasoningContentOnAssistantMessages?: boolean（:333）；maxTokensField?: 'max_completion_tokens'|'max_tokens'（:325）；supportsReasoningEffort?（:321）。注释明确：不设 compat 时按 baseUrl 自动探测（:500、types.d.ts:312-314）。
- 'deepseek' 是 pi-ai 内置已知 provider（types.d.ts:8 KnownProvider 联合含 'deepseek'）。内置模型在 models.generated.js:3593-3632 提供两个：'deepseek-v4-flash' 与 'deepseek-v4-pro'，均 api='openai-completions'、provider='deepseek'、baseUrl='https://api.deepseek.com'、compat={requiresReasoningContentOnAssistantMessages:true, thinkingFormat:'deepseek'}、reasoning:true、thinkingLevelMap={minimal:null,low:null,medium:null,high:'high',xhigh:'max'}、contextWindow:1000000、maxTokens:384000。
- getModel(provider, modelId) 取内置 Model：getModel<TProvider extends KnownProvider, TModelId>(provider, modelId): Model<...>（pi-ai/dist/models.d.ts:6）。即 getModel('deepseek','deepseek-v4-pro') 直接得到带正确 compat 的 Model<'openai-completions'>，无需手写字段。但它写死 baseUrl='https://api.deepseek.com'，若要走自定义 LLM_BASE_URL 需 getModel 后覆盖 .baseUrl，或仍手写 Model（当前 src/model.ts:20-33 即手写，但漏了 compat/thinkingLevelMap/reasoning:true）。
- AuthStorage.setRuntimeApiKey(provider, apiKey): void —— 这就是「运行期 API key 仅注入内存」的正确入口（auth-storage.d.ts:63；实现 auth-storage.js:172-174 仅 this.runtimeOverrides.set(provider, apiKey)，一个内存 Map，不写文件、不打日志）。配套 removeRuntimeApiKey(provider)（:179）。
- AuthStorage.getApiKey 解析优先级（auth-storage.js:380-433，对应 d.ts:124-134 注释）：1) runtimeOverrides（runtime override，最高优先，命中即 return，:382-385）→ 2) auth.json 里的 api_key（:386-389）→ 3) OAuth token（:390-424）→ 4) 环境变量 getEnvApiKey（:426-428）→ 5) fallbackResolver（仅当 options.includeFallback!==false，:430-431）。
- ModelRegistry 用 model.provider 作为 key 去 AuthStorage 取 key：getApiKeyAndHeaders(model)（model-registry.js:569-600）内部 await this.authStorage.getApiKey(model.provider, { includeFallback:false })（:572）。因此 setRuntimeApiKey 的第一个参数必须等于 model.provider（即 'deepseek'），否则取不到。hasConfiguredAuth(model) 走 authStorage.hasAuth(model.provider)（:540-543）。
- 纯内存装配可用：AuthStorage.inMemory(data?)（auth-storage.d.ts:58；js:163-165 用 InMemoryAuthStorageBackend，不碰磁盘）。ModelRegistry.inMemory(authStorage)（model-registry.d.ts:30；js:302-303 以 modelsJsonPath=undefined 构造，loadModels 在 :328 因 this.modelsJsonPath 为空而跳过读 models.json）——即不读 ~/.pi 下任何 auth.json / models.json。
- getEnvApiKey('deepseek') 映射到环境变量 DEEPSEEK_API_KEY（env-api-keys.js:98 'deepseek':'DEEPSEEK_API_KEY'）。注意现有 src/model.ts 用的是 LLM_API_KEY/LLM_BASE_URL/LLM_MODEL（自定义名），不会被 getEnvApiKey 自动识别——这正是要改用 setRuntimeApiKey 注入的原因。
- registerBuiltInApiProviders(): void（pi-ai/dist/providers/register-builtins.d.ts:32）注册所有内置 API provider 的 stream 实现（含 streamOpenAICompletions/streamSimpleOpenAICompletions :28-29）。pi-ai/dist/stream.d.ts:1 顶部 import './providers/register-builtins.ts' 有副作用；streamSimple<TApi>(model, context, options?)（stream.d.ts:6）按 model.api 路由到对应 provider。
- CreateAgentSessionOptions 没有 continueSession 字段——sdk.d.ts:108 的 JSDoc 示例（:89-91）写了 continueSession: true 但接口 :11-57 并无此键，是文档与类型不一致的陷阱。会话延续应走 sessionManager（:51）/ SessionManager。
- 工具/思考等级相关旁证（非本区域但装配会用到）：tools?: string[] 允许名单、excludeTools?、customTools?: ToolDefinition[]、noTools?: 'all'|'builtin'（sdk.d.ts:36-48）；thinkingLevel?: ThinkingLevel（:23），ThinkingLevel='minimal'|'low'|'medium'|'high'|'xhigh'（types.d.ts:12，注意无 'off'；'off' 属于 ModelThinkingLevel:13）。

**用法草图**
```ts
// 目标：装配一个指向 DeepSeek(OpenAI 兼容) 的 createAgentSession，API key 仅注入内存。\n// 全部符号来自 @earendil-works/pi-coding-agent 与 @earendil-works/pi-ai，均已 file:line 核对。\nimport { createAgentSession, AuthStorage, ModelRegistry } from \"@earendil-works/pi-coding-agent\";\nimport { getModel, type Model } from \"@earendil-works/pi-ai\";\n// 注意：createAgentSession 路径内部已经 import 了 register-builtins（有副作用），\n// 但显式调用更稳妥；若直接用 streamSimple 才必须先 registerBuiltInApiProviders()。\n\nconst PROVIDER = \"deepseek\"; // 必须与 model.provider 一致，否则 setRuntimeApiKey 取不到\n\n// 1) 构造 Model<\"openai-completions\">\n//    路线A（推荐，自带正确 compat/thinkingLevelMap/reasoning）：取内置再按需覆盖 baseUrl/id\nfunction buildDeepSeekModel(): Model<\"openai-completions\"> {\n  const base = getModel(\"deepseek\", \"deepseek-v4-pro\"); // models.generated.js:3613\n  return {\n    ...base,\n    id: process.env.LLM_MODEL ?? base.id,\n    baseUrl: process.env.LLM_BASE_URL ?? base.baseUrl, // 自定义端点时覆盖\n    // base.compat 已是 { requiresReasoningContentOnAssistantMessages:true, thinkingFormat:\"deepseek\" }\n  };\n}\n//    路线B（手写，若不想依赖内置 id）：务必补上 compat，否则非官方 baseUrl 下自动探测会失准\n//    return { id, name:\"DeepSeek\", api:\"openai-completions\", provider:\"deepseek\",\n//      baseUrl, reasoning:true, thinkingLevelMap:{minimal:null,low:null,medium:null,high:\"high\",xhigh:\"max\"},\n//      input:[\"text\"], cost:{input:0,output:0,cacheRead:0,cacheWrite:0}, contextWindow:1000000, maxTokens:384000,\n//      compat:{ thinkingFormat:\"deepseek\", requiresReasoningContentOnAssistantMessages:true } };\n\n// 2) 纯内存 AuthStorage + 运行期注入 key（绝不落盘/打日志）——auth-storage.js:172、380-385\nconst authStorage = AuthStorage.inMemory();           // InMemoryAuthStorageBackend，不碰磁盘\nauthStorage.setRuntimeApiKey(PROVIDER, process.env.LLM_API_KEY ?? \"\"); // runtimeOverrides Map，最高优先级\n\n// 3) 纯内存 ModelRegistry（不读 ~/.pi/models.json）——model-registry.js:302、328\nconst modelRegistry = ModelRegistry.inMemory(authStorage);\n\n// 4) 装配会话\nconst model = buildDeepSeekModel();\nconst { session } = await createAgentSession({\n  model,\n  authStorage,\n  modelRegistry,\n  thinkingLevel: \"off\",          // 注意 \"off\" 仅在 ModelThinkingLevel；ThinkingLevel 不含 \"off\"，类型上 thinkingLevel?: ThinkingLevel\n  // tools / customTools / cwd / agentDir / sessionManager 按需补\n});\n// 之后会话内 LLM 调用：ModelRegistry.getApiKeyAndHeaders(model) → authStorage.getApiKey(\"deepseek\")\n// → 命中 runtimeOverrides 返回内存里的 key（model-registry.js:572）。
```

**坑/约束**
- setRuntimeApiKey 的 provider 参数必须严格等于 model.provider（'deepseek'）。ModelRegistry.getApiKeyAndHeaders 用 model.provider 去查（model-registry.js:572）。现有 src/model.ts 的 provider 已是 'deepseek'，OK；但若改 provider 名则两处要同步。
- 现有 src/model.ts:20-33 手写的 DeepSeek Model 漏了三项关键字段：reasoning（写死 false）、thinkingLevelMap、compat。对官方 baseUrl 'https://api.deepseek.com' 靠 URL 自动探测可能仍工作，但一旦走自定义 LLM_BASE_URL（非官方域名），thinkingFormat 自动探测会落到默认 'openai' 而非 'deepseek'，导致 reasoning/思考参数格式错误。迁移到 createAgentSession 时应补 compat（或用 getModel 取内置再覆盖 baseUrl）。
- 环境变量名不一致陷阱：getEnvApiKey('deepseek') 只认 DEEPSEEK_API_KEY（env-api-keys.js:98），而项目用 LLM_API_KEY。因此不能指望环境变量自动注入，必须显式 setRuntimeApiKey(LLM_API_KEY)（这也恰好满足『仅内存』要求）。
- AuthStorage.create()/ModelRegistry.create() 缺省会指向 ~/.pi/agent 下的 auth.json/models.json（sdk.d.ts:17-19 缺省值、model-registry.js:299）。要严格『仅内存、不落盘、不读盘』必须显式传 AuthStorage.inMemory() + ModelRegistry.inMemory(authStorage)，否则 createAgentSession 会自建文件后端。
- createAgentSession 的 JSDoc 示例用了 continueSession: true（sdk.d.ts:89-91），但 CreateAgentSessionOptions 接口里没有该字段（:11-57）。照抄会 TS 报错；会话延续要用 sessionManager。
- thinkingLevel 类型为 ThinkingLevel（不含 'off'，types.d.ts:12）。现有 agent.ts:119 传 thinkingLevel:'off' 是给 pi-agent-core 的 Agent；迁到 pi-coding-agent 的 createAgentSession 时，'off' 不在 ThinkingLevel 联合内（'off' 属于 ModelThinkingLevel）。若要『关思考』需确认 createAgentSession 接受何值——见 openQuestions。
- ModelRegistry 当前文件证据中未导出独立的『把任意 Model 注册进 registry』方法供 getAll 列出；registry 的内置/custom 来自内置表 + models.json。但 createAgentSession 直接接收 model 参数（sdk.d.ts:21），所以自定义 DeepSeek Model 通过 options.model 传入即可被会话使用，无需先注册进 registry——registry 主要负责 key/headers 解析。registerProvider（model-registry.d.ts:96）是另一条路（动态注册 provider+models），本场景非必需。

**待核实（实现期）**
- createAgentSession 在 thinkingLevel 未传或传非法值时如何处理『关思考』？sdk.d.ts:22 注释说缺省 'medium' 并 clamp 到模型能力，但 DeepSeek 内置 thinkingLevelMap 把 minimal/low/medium 都设为 null（=该档不支持）。要确认：传 thinkingLevel:'high'(→'high') 与不传(默认 medium→null) 的实际行为，以及是否有等价『off』入口（可能需在 agent-session 层，未在本次读的 sdk.d.ts 内）。
- AuthStorage.setRuntimeApiKey 注入的 key 是否绝对不进任何日志？已确认实现仅 Map.set（auth-storage.js:172-174），但 createAgentSession 下游（provider stream / onPayload / 诊断）是否会在 debug 下打印 headers.Authorization 未在本批文件中核验，需要时再查 providers/openai-completions.js 的请求构造与 diagnostics。
- 若走自定义 LLM_BASE_URL（OpenAI 兼容第三方而非真 DeepSeek），compat.maxTokensField / supportsReasoningEffort 是否需显式设？内置 deepseek 条目未显式给 maxTokensField（依赖 URL 自动探测），换域名后默认值未知，建议联调时实测或显式钉死 compat。
- createAgentSession 是否要求事先 registerBuiltInApiProviders()？stream.d.ts:1 顶层 import 有副作用，理论上 import createAgentSession 链路即触发；但现有 agent.ts:110 仍显式 ensureProviders()。迁移时是否仍需显式调用未在 sdk.js 内逐行确认（本次只读了 sdk.d.ts）。

### 工具注册与 write 冲突：现有 8 个 AgentTool 直接作为 createAgentSession 的 customTools，以及自定义 write 与内置 write 的消解

**关键 API 事实**
- 【结论先行】现有 8 个 `AgentTool<typeof Params>` 对象（parseMaterial/artifactWrite/stageGate/emitTaskEvent/delegate/fileWrite/skillPropose/skillApply）可以**零改造**直接赋给 `createAgentSession({ customTools })`。已用 agent-service 本地真实 tsc（typescript 5.5.4，--strict --module NodeNext）对真实业务对象 `parseMaterialTool`/`allTools: AgentTool<any>[]`/`fileWriteTool` 跑赋值与调用探针，全部 EXIT=0；负例（缺 label/description）正确报 TS2739，证明探针在真校验。
- 字段对齐：`ToolDefinition`（pi-coding-agent/dist/core/extensions/types.d.ts:328-359）必填 `name/label/description/parameters/execute`；`AgentTool`（pi-agent-core/dist/types.d.ts:319-337）extends pi-ai 的 `Tool`（pi-ai/dist/types.d.ts:239-243，含 `name/description/parameters`）并补 `label/execute`。两者必填字段完全一致，现有工具每个都已写 name/label/description/parameters/execute（如 parseMaterial.ts:12-22）。
- execute 签名差异（关键但**不阻断**赋值）：`AgentTool.execute = (toolCallId, params, signal?, onUpdate?) => Promise<AgentToolResult<TDetails>>`（types.d.ts:328）；`ToolDefinition.execute(toolCallId, params, signal, onUpdate, ctx: ExtensionContext) => Promise<AgentToolResult<TDetails>>`（types.d.ts:354）。差异＝ToolDefinition 多第 5 参 `ctx`，且 signal/onUpdate 在 ToolDefinition 里是必填位、在 AgentTool 里是可选。TS 函数参数 arity 允许「少参函数」赋给「多参函数类型」，故现有 2 参写法（`execute: async (_id, params) => …`，见所有工具）合法。`AgentToolResult`/`AgentToolUpdateCallback` 是同一符号（extensions/types.d.ts:10、:32 从 pi-agent-core 再导出），无跨包类型不一致。
- `AgentToolResult<T>` 形状（pi-agent-core/dist/types.d.ts:305-315）：`{ content: (TextContent|ImageContent)[]; details: T; terminate?: boolean }`。现有 `textResult`（helpers.ts:5-7）产出 `{ content:[{type:'text',text}], details }`，完全匹配。
- `CreateAgentSessionOptions`（sdk.d.ts:11-57）与 write 冲突相关的四个字段：`noTools?: 'all'|'builtin'`（:36）、`tools?: string[]` 允许名单（:44）、`excludeTools?: string[]` 拒绝名单（:46）、`customTools?: ToolDefinition[]`（:48）。
- 【消解 write 冲突的核心机制】自定义 `write` 会**按 name 覆盖**内置 write，不是共存：`_refreshToolRegistry` 先把 base 内置工具放进 Map，再 `for(const tool of allCustomTools) definitionRegistry.set(tool.definition.name, …)`（agent-session.js:1836-1841），运行时注册表同理 `toolRegistry.set(tool.name, tool)`（:1863-1866）。Map.set 同名即替换 → 最终只有一个 `write`，且是自定义的那个。fileWrite.ts:18 的 `name:'write'` 正是这种覆盖。
- `noTools` 的确切语义（sdk.js:156-160，落地映射）：`allowedToolNames = options.tools ?? (noTools==='all' ? [] : undefined)` —— `noTools:'builtin'` **不**设允许名单（保持 undefined，自定义工具不受限）；`initialActiveToolNames = (tools? tools : noTools? [] : ['read','bash','edit','write']).filter(去掉 excludeTools)` —— 只要 noTools 为真值（'all' 或 'builtin'），初始 active 集都是 `[]`。随后 `_refreshToolRegistry` 把「新出现在注册表里的工具」自动设为 active（agent-session.js:1881-1887 的 `!previousRegistryNames.has(toolName)` 分支），所以自定义工具（含自定义 write）会被自动激活，而内置 read/bash/edit/write 因不在初始 active 集且非新注册项 → 保持未激活。
- `excludeTools` 的确切语义（agent-session.js:1818、1826）：`isAllowedTool(name)=(!allowed||allowed.has(name)) && !excluded?.has(name)`，**按 name** 同时作用于内置工具与 customTools（:1826 对 allCustomTools 也 filter）。因此 `excludeTools:['write']` 会把**自定义的** write 一并过滤掉（因为它也叫 write）→ 结果是一个 write 都没有。这是与 noTools 的本质区别。
- 默认 active 工具集硬编码为 `['read','bash','edit','write']`（sdk.js:156 与 agent-session.js:1918 两处一致）。
- 保留 core 回落用：`createAgentSession` 来自 `@earendil-works/pi-coding-agent`（0.78.0，在 package.json 是 optionalDependencies），与 pi-agent-core/pi-ai 同为 0.78.0。`ToolDefinition` 类型可从包根直接 `import type { ToolDefinition } from '@earendil-works/pi-coding-agent'`（index.d.ts 已 re-export）。

**用法草图**
```ts
// 目标：CodingAgentSession 用 pi-coding-agent 的 createAgentSession，
// 复用现有 allTools（AgentTool<any>[]）作为 customTools，且让自定义 write 取代内置 write。
// 关键决策：用 noTools:'builtin'，**不要**用 excludeTools:['write']。

import { createAgentSession, type ToolDefinition } from \"@earendil-works/pi-coding-agent\";
import { allTools } from \"./tools/index.js\"; // 现有 8 个 AgentTool<any>，零改造

// allTools 直接当 customTools——类型已验证可赋（AgentTool 结构满足 ToolDefinition）。
// 若 TS 因 AgentTool<any> 的 any 触发个别推断噪音，可显式标注：
const customTools: ToolDefinition[] = allTools; // 探针已证 EXIT=0

const { session } = await createAgentSession({
  cwd: process.cwd(),
  customTools,
  // 只想要自定义 write、parse_material 等，不要内置 read/bash/edit/write 默认上桌：
  noTools: \"builtin\",
  // ❌ 不要写 excludeTools: [\"write\"]：它按 name 过滤，会把自定义 write 也一起删掉。
});

// 机制保证（无需额外代码）：
//  - 注册表按 name 覆盖：内置 write 被自定义 write 顶掉（agent-session.js:1836-1841/1863-1866）。
//  - noTools:'builtin' → 初始 active=[]，内置 read/bash/edit/write 不激活；
//    自定义工具因是「新注册项」被自动激活（agent-session.js:1881-1887）。
//  ⇒ 最终对 LLM 暴露的只有 8 个自定义工具，write 是受 pathGuard 约束的那个。

// —— 变体：若想内置 read/bash/edit 也保留、只用自定义 write 覆盖内置 write ——
// 不要 noTools；customTools 里的 write 已覆盖内置 write，但默认 active 集仍含 'write'，
// 指向的是覆盖后的自定义 write（同名同槽），其余 read/bash/edit 照常可用：
const { session: s2 } = await createAgentSession({
  cwd: process.cwd(),
  customTools, // 其中 fileWriteTool.name===\"write\" 覆盖内置
  // 不传 noTools / excludeTools
});
// 但注意：此时 parse_material/delegate 等其余自定义工具也会被自动激活（新注册项）。

// execute 第 5 参 ctx：现有工具用不到（都是 2 参 (_id, params)），无需改。
// 将来若某工具要用 ctx.signal / ctx.ui，再把该工具单独改成 5 参签名即可，互不影响。
```

**坑/约束**
- **最大的坑**：`excludeTools:['write']` 与「自定义 write 覆盖内置 write」是互斥目的。excludeTools 按 name 过滤且同时作用于 customTools（agent-session.js:1818/1826），排掉 'write' 会连自定义 write 一起排掉，结果一个 write 都没有。要「换掉 write」请用 `noTools:'builtin'`（或干脆什么都不传，靠 Map 同名覆盖），不要用 excludeTools。
- `noTools:'builtin'` 的字面名字有误导：它并非『从注册表删掉内置工具』，而是『初始 active 集设空』。内置工具仍在注册表里，只是默认不激活；运行期可被 `setActiveTools`/extension 再激活。真正让自定义 write「物理顶替」内置 write 的是 Map 按 name `.set` 覆盖（agent-session.js:1836-1841），与 noTools 无关。
- `noTools:'builtin'` 会让**全部** 8 个自定义工具都自动上桌（agent-session.js:1881-1887 把新注册项加进 active）。如果某阶段只想暴露部分工具，noTools 不够用，应改用 `tools: ['write','parse_material', ...]` 显式允许名单（allowlist 模式下只有名单内的被激活，见 agent-session.js:1869-1875）。
- execute 签名是「少参赋多参」靠 TS 结构兼容通过，但**运行时** pi-coding-agent 会以 5 参调用 execute（types.d.ts:354）。现有工具忽略 signal/onUpdate/ctx 没问题（JS 多余实参被丢弃），但若现有工具把第 3/4 参当别的用就会出错——核查过 8 个工具均为 `(_id, params)` 两参，安全。
- `allTools` 标注为 `AgentTool<any>[]`（tools/index.ts:13）。`any` 参数 schema 在赋给 `ToolDefinition[]` 时探针已验证通过；但如果将来某工具改用更严格的泛型且 execute 返回的 details 类型收窄，仍建议保持 `AgentTool<typeof Params>` 单工具标注以免推断意外。
- pi-coding-agent 是 `optionalDependencies`（package.json）。CodingAgentSession 顶层 import 它会让该依赖变成事实硬依赖；P0「探测即回落」灰度若要在缺包时仍能跑 core 路径，需用动态 import 并 try/catch，勿在模块顶层静态 import createAgentSession。

**待核实（实现期）**
- 本调研只验证了「类型可赋值」与「注册/激活/排除的静态语义」，未实际启动一次 createAgentSession 跑通一轮 LLM 工具调用来端到端确认覆盖后的 write 真的被调用、内置 write 真的不出现在 tool schema 里。建议落地后加一个最小 e2e：noTools:'builtin' + customTools=allTools，断言 session.getActiveTools()/getAllTools() 只含 8 个自定义名且 write 指向自定义实现。
- `createAgentSession` 需要 model/authStorage/modelRegistry 才能真正起会话（sdk.d.ts:17-21 有默认值但要求 ~/.pi/agent 或注入）。本任务范围限于工具注册，未覆盖 CodingAgentSession 如何注入 model 与 API Key（属另一调研区域）。
- 现有 hooks（pathGuard/redact/audit/compaction，在 src/hooks/*）在 pi-agent-core 里靠 `beforeToolCall`/`afterToolCall`（types.d.ts:242 附近）挂载；迁到 pi-coding-agent 后等价能力是 extension 的 `tool_call`(可 block)/`tool_result` 事件（extensions/types.d.ts:811-812、716-732）。本区域未深入 hooks 迁移映射，需单列调研。

### pi-coding-agent 扩展系统（ExtensionFactory/ExtensionAPI/ExtensionContext）——把 pathGuard / HITL / audit / compaction 四钩子接入新内核

**关键 API 事实**
- 类型入口：`ExtensionFactory = (pi: ExtensionAPI) => void | Promise<void>`（types.d.ts:1005）。它是「注册器」：在工厂体内对 `pi.on(...)` / `pi.registerTool(...)` 同步调用即完成全部钩子绑定。四钩子全部通过 `pi.on(事件名, handler)` 注册，不再走旧 pi-agent-core 的 Agent 构造选项。
- 事件→处理器签名：`ExtensionHandler<E,R> = (event: E, ctx: ExtensionContext) => Promise<R|void> | R | void`（types.d.ts:781）。所有相关 handler 都可为 async，runner 内部对每个 handler 串行 `await`（runner.js:601/649 等），因此 HITL 在 handler 里 `await` 真人决议会真正阻塞工具执行。
- pathGuard + HITL（工具执行前 block）：`pi.on('tool_call', handler)`。`ToolCallEvent` 携带 `{type:'tool_call', toolName, toolCallId, input}`（types.d.ts:588-630）。返回 `ToolCallEventResult = { block?: boolean; reason?: string }`（types.d.ts:716-720）。返回 `{block:true, reason}` 即阻止该工具执行；runner.emitToolCall 一旦遇到 `result.block` 立刻 return 短路后续 handler（runner.js:602-606）。
- tool_call 的 block 落地路径：SDK 把 runner.emitToolCall 挂到底层 Agent 的 `beforeToolCall`（agent-session.js:178-189），返回 `{block:true,reason}` 即阻止执行；该 reason 作为「工具被拒」反馈回 LLM。注意 emitToolCall 对 handler **不** try/catch（runner.js:600-608），handler 抛错会沿 agent-session.js:191-196 冒泡为 'Extension failed, blocking execution'——也能阻止执行，但更粗暴；优先用 `{block:true}` 而非 throw。
- tool_call 改写入参（redact 适配）：不能靠返回值改参数。文档明确 `event.input` 可变，**就地 mutate** 才能改工具实参，后续 handler 看到已改后的 input，且 mutate 后不会重新做 schema 校验（types.d.ts:624-630 注释 + ToolCallEventResult.block 注释「To modify arguments, mutate event.input in place instead」）。当前 redact 是纯函数返回新对象，接入时需改为把脱敏结果逐字段写回 `event.input`，否则脱敏不生效（仅可用于 HITL 预览/审计副本）。
- audit（工具执行后回调）：`pi.on('tool_result', handler)`。`ToolResultEvent` 携带 `{toolName, toolCallId, input, content, isError, details}`（types.d.ts:631-671）。审计只读，handler 返回 `undefined` 即可（不改结果）；若返回 `ToolResultEventResult={content?,details?,isError?}` 会覆盖结果（types.d.ts:728-732）。SDK 把 runner.emitToolResult 挂到 Agent `afterToolCall`（agent-session.js:198-220）。
- compaction（改写上下文）：`pi.on('context', handler)`。`ContextEvent={type:'context', messages: AgentMessage[]}`（types.d.ts:452-455）。返回 `ContextEventResult={messages?: AgentMessage[]}`（types.d.ts:712-714）——返回 `{messages: 新数组}` 即替换；返回 `undefined` 保持不变。runner.emitContext 串行链式传递 currentMessages，并对每个 handler 包 try/catch（出错则跳过该 handler，runner.js:639-666）。
- context 事件 = 旧 transformContext 的等价位：sdk.js:243-247 证实 `createAgentSession` 内部用 `transformContext: async (messages) => runner.emitContext(messages)` 把底层 Agent 的 transformContext 绑死到 'context' 事件。即每次 LLM 调用前触发，正是 customCompaction 该接的点。⚠️注意 messages 里**不含 system**（与现 compaction.ts 注释一致：system 由 Agent 单独持有），现有按「最近12条+追溯消息」策略可直接复用。
- 把工厂喂给内核的真实路径（关键坑）：`CreateAgentSessionOptions` **没有** `extensionFactories` 字段（sdk.d.ts:11-57，只有 `resourceLoader?` 与 `customTools?`）。要注入内联工厂必须：`new DefaultResourceLoader({ cwd, agentDir, extensionFactories:[factory], settingsManager })`（resource-loader.d.ts:56-65 有 `extensionFactories?: ExtensionFactory[]`）→ `await loader.reload()` → `createAgentSession({ resourceLoader: loader, ... })`。`extensionFactories` 也出现在 main.d.ts:9 的 MainOptions，但那是 CLI 入口，非 SDK。
- 注册时机（必在 before_agent_start 之前完成）：链路为 `loader.reload()` 内 `loadExtensionFactories` → `loadExtensionFromFactory(factory,...)` 中 `await factory(api)`（loader.js:316-321），`api.on()` 同步 push 进 `extension.handlers` Map（loader.js:151-156）。随后 createAgentSession 在构造 AgentSession 时 `resourceLoader.getExtensions()`（agent-session.js:1904）→ `new ExtensionRunner(extensionsResult.extensions,...)`（:1910）→ bindCore（:1914）。全部发生在任何 turn / before_agent_start 之前，因此工厂体内同步 `on()` 即可，无需任何延迟注册。
- ExtensionContext（handler 第二参 ctx）可用字段：`ui`（confirm/select/input/notify，print/RPC 模式下 `hasUI=false`）、`cwd`、`sessionManager`(只读)、`model`、`signal?:AbortSignal`、`isIdle()`、`abort()`、`getContextUsage()`、`compact(options)`、`getSystemPrompt()`（types.d.ts:207-236）。HITL 若想用内核自带 UI 可走 `ctx.ui.confirm()`，但本项目 HITL 走后端 pending_change，更可能在 handler 里 `await this.requestHitl(...)` 自管。
- ExtensionAPI 其它能力（备用）：`registerTool`（注册 LLM 可调工具，TypeBox 参数）、`registerCommand/registerShortcut/registerFlag/getFlag`、`sendMessage/sendUserMessage`、`appendEntry`、`getActiveTools/setActiveTools/getAllTools`、`setModel/getThinkingLevel/setThinkingLevel`、`registerProvider/unregisterProvider`、`events:EventBus`（跨扩展通信）（types.d.ts:785-939）。本任务四钩子只需 `on()`。

**用法草图**
```ts
// 目标：用一个 ExtensionFactory 把现有 4 钩子接到 pi-coding-agent。
// 全部符号名来自真实 .d.ts：ExtensionFactory / ExtensionAPI / ToolCallEvent / ToolResultEvent / ContextEvent。
import type { ExtensionFactory, ExtensionContext, ToolCallEvent, ToolResultEvent, ContextEvent } from "@earendil-works/pi-coding-agent";
import { DefaultResourceLoader, createAgentSession } from "@earendil-works/pi-coding-agent";
import { pathGuard } from "../hooks/pathGuard.js";
import { redact } from "../hooks/redact.js";
import { postAudit } from "../hooks/audit.js";
import { customCompaction } from "../hooks/compaction.js";

// deps 由 CodingAgentSession 注入：sessionId + HITL 决议（返回 Promise<boolean>）。
function makeHooksFactory(deps: {
  sessionId: string;
  hitlMode: () => "Auto" | "Semi" | "Manual";
  requestHitl: (tool: string, redactedInput: unknown) => Promise<boolean>;
}): ExtensionFactory {
  const SENSITIVE = new Set(["write", "edit", "bash", "delegate"]); // 复刻现 agent.ts 的 SENSITIVE
  return (pi) => {                       // 工厂体：同步 on() 即完成注册（务必在 createAgentSession 之前由 loader 跑掉）
    // 1) pathGuard + HITL —— 工具执行【前】。返回 {block:true} 阻止；await HITL 真阻塞。
    pi.on("tool_call", async (event: ToolCallEvent, _ctx: ExtensionContext) => {
      const call = { name: event.toolName, input: event.input };
      const guard = pathGuard(call);                 // 同步、零 IO denylist
      if (guard.block) return { block: true, reason: guard.reason };  // ← ToolCallEventResult
      if (deps.hitlMode() !== "Auto" && SENSITIVE.has(event.toolName)) {
        const allow = await deps.requestHitl(event.toolName, redact(event.input)); // redact 仅作 HITL 预览副本
        if (!allow) return { block: true, reason: "HITL denied" };
      }
      // 若要真正脱敏【喂给工具】的入参：必须就地改 event.input（不能靠返回值）：
      //   const r = redact(event.input); Object.assign(event.input as object, r);
      return undefined;                              // 放行
    });

    // 2) audit —— 工具执行【后】。只读，返回 undefined 不改结果。
    pi.on("tool_result", async (event: ToolResultEvent) => {
      await postAudit({ session: deps.sessionId, tool: event.toolName, input: event.input }).catch(() => {});
      return undefined;
    });

    // 3) compaction —— 每次 LLM 调用前改写上下文。返回 {messages}。
    pi.on("context", async (event: ContextEvent) => {
      const messages = await customCompaction(event.messages); // 现成 (AgentMessage[])=>Promise<AgentMessage[]>
      return { messages };                           // ← ContextEventResult；返回 undefined 则不改
    });
  };
}

// 装配：把工厂经 ResourceLoader 注入（createAgentSession 选项本身没有 extensionFactories）。
async function buildSession(id: string, cwd: string, agentDir: string) {
  const loader = new DefaultResourceLoader({
    cwd, agentDir,
    extensionFactories: [ makeHooksFactory({ sessionId: id, hitlMode, requestHitl }) ],
    // settingsManager: SettingsManager.create(cwd, agentDir)  // 按需
  });
  await loader.reload();                              // ← 此处 await factory(api) 跑完，handlers 注册完毕
  const { session } = await createAgentSession({
    resourceLoader: loader,
    // model / tools / customTools / sessionManager 按现有 agent.ts 迁移
  });
  return session;                                     // 之后任何 turn 都已带四钩子
}
```

**坑/约束**
- 最大坑：`createAgentSession(options)` 的 `CreateAgentSessionOptions` 里【没有】`extensionFactories`（sdk.d.ts:11-57）。直接传会被忽略。必须经 `DefaultResourceLoader({extensionFactories:[...]})` + `loader.reload()`，再把 loader 传 `createAgentSession({resourceLoader})`。`extensionFactories` 仅存在于 DefaultResourceLoaderOptions(resource-loader.d.ts:65) 与 CLI MainOptions(main.d.ts:9)。
- 旧 Agent 选项 `transformContext/beforeToolCall/afterToolCall` 在 pi-coding-agent 下【不要再传】。SDK 已在内部把它们绑死到扩展事件总线：transformContext→'context'(sdk.js:243)、beforeToolCall→emitToolCall(agent-session.js:178)、afterToolCall→emitToolResult(agent-session.js:198)。现 src/agent.ts:127-148 那套 Agent-options 写法是 pi-agent-core 旧法，迁移时整体改为本工厂的 on() 注册，否则会双重拦截或不生效。
- redact 接入语义变了：现 redact 是【纯函数返回新对象】，但 tool_call 改实参必须【就地 mutate event.input】（types.d.ts 注释 + ToolCallEventResult.block 注释明确「mutate event.input in place」，且 mutate 后不重做校验）。若只 `redact(event.input)` 不写回，工具仍拿到原始未脱敏入参；当前现实只把 redact 结果用于 HITL 预览，没改真实入参——若要真脱敏喂工具需 Object.assign 回 event.input。
- block 与 throw 不等价：返回 `{block:true,reason}` 是干净阻止并把 reason 反馈 LLM（emitToolCall 短路，runner.js:604）。而 emitToolCall 对 handler **不** try/catch（与 emitContext/emitUserBash 不同），handler 抛异常会冒泡成 agent-session.js:195 的 'Extension failed, blocking execution' 同样阻止但语义粗暴、reason 丢失。HITL 拒绝务必用 {block:true} 而非 throw。
- compaction 的 messages 不含 system：sdk.js 把底层 Agent 的 transformContext 直接转给 'context' 事件，传入的就是底层 messages（system 由 Agent 单独持有）。现 compaction.ts 的注释/策略（最近12条+含 ORD-/CRD-/PRD-/RTM 的历史消息）正与此假设一致，可直接复用，无需在 messages 里找 system。
- context handler 出错会被静默吞掉：emitContext 对每个 handler 包 try/catch，抛错则跳过该 handler 并 emitError，但【不中断】流程，上下文按未改写继续（runner.js:653-663）。compaction 内部 bug 不会炸 agent，但也不会压缩——需自行保证不抛。
- 多 handler 串行 + 链式：同一事件多个 handler 按扩展顺序、handler 顺序串行 await。tool_call 任一返回 block 即短路其余；context 把 currentMessages 链式往下传（前一个的输出是后一个的输入）。本项目目前一个工厂注册四钩子，无顺序冲突，但要知道未来加 Critic 等扩展时是串行叠加。

**待核实（实现期）**
- 现有 `src/kernel/codingSession.ts` 仍是「探测即回落」脚手架，只声明了 `createAgentSession(opts)` 的最小接口且 opts 里写了 `tools?:unknown[]`，与真实 `CreateAgentSessionOptions`（用 `customTools`/`resourceLoader`，无顶层 `extensionFactories`）不一致。落地 CodingAgentSession 时该文件需按本调研重写其 opts 形态——是否在本任务范围内，请确认。
- HITL 决议来源：内核自带 `ctx.ui.confirm()`（print/RPC 模式 hasUI=false 不可用）vs 项目既有「后端 pending_change + hitl.request 等真人确认」。本调研按后者（在 handler 内 await 自管的 requestHitl）给伪代码；若要改用 ctx.ui 路径，结论需调整。请确认 HITL 走哪条。
- redact 是否真要改写【喂给工具】的入参（就地 mutate event.input），还是维持现状仅用于 HITL/审计预览副本？两者实现不同（mutate vs 纯函数），影响是否会改变工具真实行为。当前现实代码是后者，但任务措辞未明确，需产品确认。
- `agentDir`（~/.pi/agent 或 project/.pi）与 SessionManager 的具体选择（持久化 vs inMemory）未在本区域调研，属 CodingAgentSession 装配细节，需另查 sdk/SessionManager 后确定，本结论未覆盖。

### 事件流映射：pi-coding-agent AgentSession.subscribe → 现有 4 个实发 WS 事件（message.delta / message.end / tool.call / hitl.request）

**关键 API 事实**
- AgentSession.subscribe(listener: AgentSessionEventListener): () => void —— 注册监听返回退订函数。listener 收到的是 union 类型 AgentSessionEvent（agent-session.d.ts:79 / 实现 .js:437-446，listener 推入 _eventListeners）。
- AgentSessionEvent = Exclude<AgentEvent,{type:'agent_end'}> | {type:'agent_end';messages:AgentMessage[];willRetry:boolean} | {type:'queue_update';steering;followUp} | {type:'compaction_start';reason} | {type:'session_info_changed';name} | {type:'thinking_level_changed';level} | {type:'compaction_end';...} | {type:'auto_retry_start';...} | {type:'auto_retry_end';...}（agent-session.d.ts:40-77）。即：核心 AgentEvent 全部 + 会话特有事件，其中仅 agent_end 被会话层重新包装加 willRetry。
- 底层核心 AgentEvent union（pi-agent-core/dist/types.d.ts:354-392）共 9 种：agent_start | agent_end{messages} | turn_start | turn_end{message,toolResults} | message_start{message} | message_update{message,assistantMessageEvent} | message_end{message} | tool_execution_start{toolCallId,toolName,args} | tool_execution_update{toolCallId,toolName,args,partialResult} | tool_execution_end{toolCallId,toolName,result,isError}。
- _handleAgentEvent（agent-session.js:241-301）把每个核心事件原样 _emit 给所有 subscribe 监听者（.js:267：`this._emit(event.type==='agent_end' ? {...event, willRetry:...} : event)`）。结论：subscribe 监听者确实能收到 message_update / tool_execution_start / tool_execution_end / agent_end，字段同核心定义。
- 文本增量来自 message_update.assistantMessageEvent，其类型 AssistantMessageEvent（pi-ai/dist/types.d.ts:257-310）含：start | text_start{contentIndex,partial} | text_delta{contentIndex,delta:string,partial} | text_end{contentIndex,content,partial} | thinking_start/thinking_delta{delta}/thinking_end | toolcall_start/toolcall_delta{delta}/toolcall_end{toolCall} | done{reason,message} | error{reason,error}。正文增量只取 type==='text_delta' 的 .delta（排除 thinking_delta / toolcall_delta）。
- 工具执行事件确切名与字段：tool_execution_start{toolCallId:string, toolName:string, args:any}；tool_execution_end{toolCallId:string, toolName:string, result:any, isError:boolean}。无 'tool_start'/'tool_end' 之类别名（types.d.ts:376-392）。
- 整轮边界 = await session.prompt()。prompt() 末尾 `await this._runAgentPrompt(messages)`（.js:826）；_runAgentPrompt = `await this.agent.prompt(); while(await this._handlePostAgentRun()) await this.agent.continue();`（.js:655-665）。故一次 session.prompt() 内部可能跑多个 continue 子轮，底层每个 run-call 各发一个 agent_end（spike 测试 turn-boundary.spike.test.ts:40-51 实测：每 prompt() 恰一个 agent_end；coding 会话一轮含 N 次 continue 会发 N+1 个 agent_end）。
- HITL 注入点变更：pi-coding-agent 的 AgentSession 在 _installAgentToolHooks（.js:177-219）里已占用 inner agent.beforeToolCall/afterToolCall，转发给 extension runner 的 tool_call/tool_result 处理器。tool_call 处理器返回 ToolCallEventResult{block?:boolean; reason?:string}（extensions/types.d.ts:716-720）——与现有 agent.ts beforeToolCall 返回的 {block,reason} 同形。tool_call 事件 input 可原地 mutate 改入参（types.d.ts:624-630）。
- createAgentSession(options?: CreateAgentSessionOptions): Promise<{session:AgentSession; extensionsResult; modelFallbackMessage?}>（sdk.d.ts:108 / CreateAgentSessionOptions:11-57，含 cwd/agentDir/model/tools/customTools/resourceLoader/sessionManager 等）。
- AgentSession 还提供：get isStreaming（.d.ts:264）、abort():Promise<void>（.d.ts:402）、get state:AgentState、get messages、dispose()（.d.ts:256，彻底结束会话用）。

**用法草图**
```ts
// CodingAgentSession：用 session.subscribe 映射到 4 个实发 WS 事件。
// 关键：message.end 不在事件回调里发，而在 await session.prompt() 返回后发（P0.0a 整轮边界）。

import { createAgentSession, type AgentSession } from "@earendil-works/pi-coding-agent";

const { session } = await createAgentSession({ cwd, agentDir, model, /* tools/customTools/resourceLoader/sessionManager */ });

// —— 事件映射（注意：这里只处理 3 类，message.end 不在此发）——
session.subscribe((ev) => {
  switch (ev.type) {
    case "message_update": {
      // 仅取正文增量：assistantMessageEvent.type === "text_delta"
      const ame = ev.assistantMessageEvent;
      if (ame.type === "text_delta" && typeof ame.delta === "string" && ame.delta) {
        this.lastText += ame.delta;
        this.emit({ type: "message.delta", text: ame.delta });
      }
      break;
    }
    case "tool_execution_start":
      this.emit({ type: "tool.call", tool: ev.toolName, status: "running" });
      break;
    case "tool_execution_end":
      this.emit({ type: "tool.call", tool: ev.toolName, status: ev.isError ? "error" : "ok" });
      break;
    // ⚠️ 不要 case "agent_end" 发 message.end：一轮多 continue 会多发。
    default:
      break; // queue_update/compaction_*/auto_retry_* 等暂忽略
  }
});

// —— 整轮驱动：await prompt() 返回 = 整轮结束，这里发一次 message.end ——
async runTurn(text: string) {
  this.lastText = "";
  await session.prompt(text);   // 内部跑完 initial + 所有 continue 才 resolve
  this.emit({ type: "message.end" });   // ← P0.0a：边界在此，不在事件回调
  return this.lastText;
}

// —— HITL：不能再写 agent.beforeToolCall（已被会话占用）。改注册 extension 的 tool_call 处理器 ——
// 经 resourceLoader 加载一个本地 extension，在其中 pi.on("tool_call", handler)：
//   on("tool_call", async (event /* ToolCallEvent: {toolName,toolCallId,input} */) => {
//     if (hitlMode !== "Auto" && SENSITIVE.has(event.toolName)) {
//       const reqId = randomUUID();
//       this.emit({ type: "hitl.request", reqId, tool: event.toolName, input: redact(event.input) });
//       const allow = await waitDecision(reqId);          // resolveHitl 唤醒
//       if (!allow) return { block: true, reason: "HITL denied" };  // ToolCallEventResult
//     }
//     return undefined; // 放行（可原地 mutate event.input 改入参）
//   });
// 退订/结束：session.dispose()。中断当前轮：await session.abort()。
```

**坑/约束**
- message.end 绝不能从 agent_end 事件发：spike 实测一次 session.prompt() 含 N 次 continue 时底层发 N+1 个 agent_end（turn-boundary.spike.test.ts:40-51）。现有 core 内核 agent.ts:163-165 把 message.end 挂在 agent_end 上是因为 pi-agent-core 的 Agent 一个 prompt() 只发一个 agent_end；迁到 pi-coding-agent 后该前提不成立，必须改成 await session.prompt() 返回后发一次。
- subscribe 收到的是会话层 union（含 message_update/tool_execution_*/agent_end 等核心事件原样转发，agent_end 额外带 willRetry）。但底层核心 Agent 暴露的 subscribe 与会话 subscribe 是两层：会话内部已 this.agent.subscribe(this._handleAgentEvent)（.js:132），业务代码应订阅【会话】的 subscribe，不要再去订阅 inner agent。
- HITL 注入点变了：pi-coding-agent 的 AgentSession 在构造期就把 inner agent.beforeToolCall/afterToolCall 接管给 extension runner（.js:177-219）。若沿用现有 agent.ts 直接赋值 agent.beforeToolCall 会被覆盖/冲突。HITL 拦截须改走 extension 的 on('tool_call') 处理器，返回 {block:true,reason} 阻断——返回形状与现有一致，但挂载机制不同。
- 正文只取 text_delta。message_update.assistantMessageEvent 还会发 thinking_delta（思考）和 toolcall_delta（工具入参 JSON 增量），二者都有 .delta:string，若不按 type 过滤会把思考内容/工具入参混进正文（现有 extractDelta agent.ts:373-378 已正确只取 text_delta，复刻时务必保留该过滤）。
- tool.call 事件用 tool_execution_start/end（执行期），不是 extensions 的 tool_call/tool_result（拦截期）。两套同名易混：tool_execution_* 是核心 AgentEvent 给 UI 看执行进度；tool_call/tool_result 是 extension 钩子用于拦截/改写。WS 的 tool.call 状态流应映射 tool_execution_start(running)/tool_execution_end(ok|error)。
- 现有 agent.ts 用 this.agent.state.tools=[] / state.systemPrompt=... 临时覆写 + waitForIdle()。pi-coding-agent 的 AgentSession 改用 setActiveToolsByName(names)（.d.ts:285）切工具、prompt(text,{...}) 走模板展开；且 systemPrompt 由 resourceLoader/extension 体系管理（prompt() 内每轮会 reset 回 _baseSystemPrompt，.js:809-816），直接改 agent.state.systemPrompt 会被下一轮重置——覆写策略需重新设计，不能照搬。
- createAgentSession 默认会启用内置工具 read/bash/edit/write 并加载 extension/resourceLoader（sdk.d.ts:30-50）。若要复刻现有「纯文本任务清空工具」语义，用 options.noTools:'all' 或 options.tools:[] / setActiveToolsByName([])，否则模型可能陷入工具循环（现有 runRequirement 注释 agent.ts:238 即为此清空工具）。

**待核实（实现期）**
- HITL 的 extension tool_call 处理器具体注册路径未在本次核实：需确认是经 createAgentSession 的 resourceLoader 发现本地 extension（.pi 下某约定目录），还是有 SDK 级 API 直接 on('tool_call')。ExtensionAPI.on('tool_call', handler) 签名在 extensions/types.d.ts:811 存在，但「如何把一个内联 handler 注册进 session（不写磁盘 extension 文件）」需读 sdk.js / extensions/runner.js / loader.js 进一步确认。
- session.abort() 与现有 agent.abort()+waitForIdle() 的等价性未逐行核实：AgentSession.abort():Promise<void>（.d.ts:402 注释『Abort current operation and wait for agent to become idle』）看似已含等待 idle，但是否需要额外 waitForIdle 需在集成测试确认。
- message.end 时机的边缘情况：若 prompt() 中途因 streaming 走 steer/followUp 排队分支（.js:736-748 直接 return，不进 _runAgentPrompt），await prompt() 会提前返回——此时是否该发 message.end 需按业务确定（WS 真流式下一般不会并发 prompt，但 steer 场景要小心）。
- buildModel/getApiKey/streamFn 如何接入 createAgentSession：现有 core 内核自带 model.ts 的 buildModel/streamFn/getApiKey 直接喂 new Agent；coding 内核走 ModelRegistry + AuthStorage（CreateAgentSessionOptions.model/modelRegistry/authStorage），二者鉴权/streamFn 注入路径不同，需另查 model-registry.d.ts 确认如何把本仓库的 LLM_API_KEY/自定义 streamFn 注入（属另一调研区域，本区未覆盖）。

### pi-coding-agent 新内核 AgentSession：每轮临时禁用工具 + 覆写 systemPrompt（整轮结束后恢复）的可落地写法

**关键 API 事实**
- PromptOptions（agent-session.d.ts:124-135）只有 5 个字段：expandPromptTemplates?:boolean、images?:ImageContent[]、streamingBehavior?:'steer'|'followUp'、source?:InputSource、preflightResult?:(success:boolean)=>void。【没有 tools，也没有 systemPrompt 覆写字段】——所以无法经 prompt() 的 options 做整轮覆写。
- AgentState（pi-agent-core/dist/types.d.ts:278-303）的 tools 与 systemPrompt 都【可写】：`systemPrompt: string`（line 280，普通可写属性）、`set tools(tools: AgentTool<any>[])` + `get tools()`（line 286-287，访问器，赋新数组会复制顶层数组）。messages 同为读写访问器。pendingToolCalls/isStreaming/errorMessage 是 readonly。
- AgentSession.agent 是【public readonly】（agent-session.d.ts:163 `readonly agent: Agent`），故可经 `session.agent.state.tools` / `session.agent.state.systemPrompt` 直接读写底层状态——与现有业务在 pi-agent-core 上的写法同构。
- AgentSession 暴露 get state():AgentState（agent-session.d.ts:258 → agent-session.js:`get state(){return this.agent.state}` 同义）、get systemPrompt():string（js:507-509 直接返回 this.agent.state.systemPrompt）、setModel(model)（d.ts:409，async，校验 auth 后保存到 session+settings）。
- setActiveToolsByName(toolNames:string[])（agent-session.js:542-556）是会话层【官方改工具集】入口：把名字解析成 this._toolRegistry.get(name) 得到的工具，写 this.agent.state.tools = tools，然后 this._baseSystemPrompt = this._rebuildSystemPrompt(validToolNames) 并 this.agent.state.systemPrompt = this._baseSystemPrompt。注释明确「Changes take effect on the next agent turn」。无效名字被忽略。配套 getActiveToolNames()（js:518-520，= state.tools.map(t=>t.name)）。
- 【关键陷阱来源】AgentSession.prompt()（agent-session.js:700-826）在每次发起非流式轮次时，line 795 无条件调用 this._extensionRunner.emitBeforeAgentStart(expandedText, images, this._baseSystemPrompt, this._baseSystemPromptOptions)；随后 line 810-816：若 result?.systemPrompt 为真则 state.systemPrompt = result.systemPrompt，【否则 line 815 一律 this.agent.state.systemPrompt = this._baseSystemPrompt】。即每次 prompt() 都会把 systemPrompt 重置回 _baseSystemPrompt。
- emitBeforeAgentStart（extensions/runner.js:700-714 起）实现：仅当某 extension 注册了 before_agent_start handler 且 handler 返回 result.systemPrompt!==undefined 时，才标记 systemPromptModified；末尾（runner.js:~747）`if (messages.length>0||systemPromptModified) return {...}; return undefined;`——无 handler/无修改时返回 undefined。
- BeforeAgentStartEventResult（extensions/types.d.ts:737-741）= { message?:Pick<CustomMessage,...>; systemPrompt?:string }，注释：systemPrompt「Replace the system prompt for this turn. If multiple extensions return this, they are chained.」——这是【唯一官方的「仅本轮」systemPrompt 覆写机制】，且天然每轮结束自动失效（下轮 prompt() 又从 _baseSystemPrompt 起算）。
- prompt() 对 state.tools【完全不触碰】：全函数 700-826 无任何对 state.tools 的写。改 tools 的地方只有 setActiveToolsByName（542）、_buildRuntime/reload（1662-1663 把 systemPrompt 重建）、_refreshToolRegistry。故「手动清空 state.tools」在一次 prompt() 内不会被内核还原。
- createAgentSession(options?:CreateAgentSessionOptions) 工厂（sdk.d.ts:11-66，从包根 export）支持启动期控制工具：noTools?:'all'|'builtin'、tools?:string[]（allowlist）、excludeTools?:string[]、customTools?:ToolDefinition[]、resourceLoader?、sessionManager?、model?、thinkingLevel?。返回 { session:AgentSession, extensionsResult, modelFallbackMessage? }。这是【会话级】初始工具门控，不是每轮门控。
- 现有业务（src/agent.ts，跑在旧 pi-agent-core 的裸 Agent 上）已用 save-restore 模式：runStructure/runRequirement（agent.ts:220-234 / 246-258）与 beginOverride（312-323）都做 `savedTools=state.tools; savedSys=state.systemPrompt; state.tools=[]; state.systemPrompt=override`，HTTP 同步路径在 finally 恢复，WS 异步路径（postGenerate/postEdit/postBeautify）把恢复闭包挂到 pendingRestore，在 agent_end 事件（agent.ts:163-167）里执行。这是要复刻到新内核的目标行为。

**用法草图**
```ts
// 目标：在新 pi-coding-agent 的 AgentSession 上复刻 agent.ts 的 run*/post* —— 「整轮临时禁用工具 + 覆写 systemPrompt，整轮结束后恢复」。
// 结论先行：tools 用「直接写 state.tools=[] + finally/agent_end 恢复」即可（prompt() 不动 tools）；
//          systemPrompt 不能靠「prompt 前写 state.systemPrompt」——会被 prompt() line 815 重置回 _baseSystemPrompt。
//          仅本轮 systemPrompt 覆写的【正确做法】是注册一个 before_agent_start extension，返回 {systemPrompt}（pi 保证仅本轮生效、下轮自动复原）。
//
// 持有 session: AgentSession（来自 createAgentSession({...})）。

import type { AgentSession } from "@earendil-works/pi-coding-agent";

// ===== A) 整轮覆写 systemPrompt：用一个「单次生效」的 before_agent_start 钩子 =====
// 经 resourceLoader 注册的 SDK extension 暴露 pi.on("before_agent_start", h)。
// 这里用一个可切换的「本轮覆写值」闭包：非空则覆写，消费一次后清空。
let __turnSystemOverride: string | undefined;
// 在 createAgentSession 的 customTools/extension 装配处注册一次（伪代码，extension factory 内）：
//   pi.on("before_agent_start", () => {
//     if (__turnSystemOverride === undefined) return;       // 不覆写 → 内核回落 _baseSystemPrompt
//     const sp = __turnSystemOverride;
//     return { systemPrompt: sp };                           // 仅本轮替换；下轮无 override 时自动复原
//   });
// 说明：是否「轮后清空」由你控制——若想「仅这一次」，可在 agent_end 监听里把 __turnSystemOverride=undefined。

// ===== B) 整轮禁用工具：直接写 state.tools（prompt() 不会还原它），轮末恢复 =====
// 同步 HTTP 路径（等结果，finally 恢复）：
async function runRequirementNew(session: AgentSession, kind: string, upstream: string, promptOverride?: string): Promise<string> {
  const savedTools = session.agent.state.tools;            // state 经 session.agent.state 访问（agent 是 public readonly）
  session.agent.state.tools = [];                          // 清空工具：setter 接受新数组（types.d.ts:286）
  __turnSystemOverride = promptOverride?.trim() ? promptOverride : undefined; // 经钩子做本轮 systemPrompt 覆写
  try {
    await session.prompt(`/${kind}\n${upstream}`);          // 非流式：内部 await 完成；prompt() 不碰 tools
    // …从你订阅的事件里聚合 lastText…
    return /* lastText */ "";
  } finally {
    session.agent.state.tools = savedTools;                 // 恢复工具
    __turnSystemOverride = undefined;                       // 关闭覆写（systemPrompt 由内核自然回落，无需手工写回）
  }
}

// 流式 WS 路径（不等待，靠 agent_end 恢复）：
function postGenerateNew(session: AgentSession, kind: string, upstream: string, systemPrompt?: string): void {
  const savedTools = session.agent.state.tools;
  session.agent.state.tools = [];
  __turnSystemOverride = systemPrompt?.trim() ? systemPrompt : undefined;
  const restore = () => { session.agent.state.tools = savedTools; __turnSystemOverride = undefined; };
  // 用 session.subscribe 监听整轮结束（AgentSessionEvent 的 agent_end）执行 restore：
  const off = session.subscribe((ev) => { if (ev.type === "agent_end") { restore(); off(); } });
  void session.prompt(systemPrompt?.trim() ? upstream : /* expandCommand */ `/${kind}\n${upstream}`);
}

// ===== 备选 B'（更"官方"但更重）：用 setActiveToolsByName 改工具集 =====
// const saved = session.getActiveToolNames();
// session.setActiveToolsByName([]);   // 清空；注意它会 _rebuildSystemPrompt 并把 state.systemPrompt 重写为 _baseSystemPrompt
// try { await session.prompt(...); } finally { session.setActiveToolsByName(saved); }
// —— 不推荐与「手写 state.systemPrompt 覆写」混用：setActiveToolsByName 会覆盖 systemPrompt；且若想本轮换 systemPrompt 仍须走 before_agent_start。
```

**坑/约束**
- 【最大坑】新 AgentSession.prompt() 与旧裸 Agent.prompt() 行为不同：旧的不动 systemPrompt，旧业务靠「prompt 前写 state.systemPrompt、finally 写回」就能整轮覆写；新的每次 prompt() 末尾（agent-session.js:815）都会 `state.systemPrompt = this._baseSystemPrompt`，把你 prompt 前手写的覆写值【冲掉】。所以直接照搬 agent.ts:223/249/317 的 `state.systemPrompt=override` 到新内核【对 systemPrompt 无效】（覆写会在发请求前一刻被重置）。
- 因此「仅本轮 systemPrompt 覆写」必须走 before_agent_start extension 返回 {systemPrompt}（types.d.ts:739-741 明示 for this turn、多 extension 链式）。这是会话层唯一的合法每轮覆写点；且天然「轮后失效」——下一轮没有 override 时内核自动回到 _baseSystemPrompt，不必手工恢复 systemPrompt。
- PromptOptions 里【没有】tools / systemPrompt 字段（agent-session.d.ts:124-135 全列），不要臆想经 session.prompt(text,{tools:[],systemPrompt:...}) 覆写——TS 会报错，且功能不存在。
- tools 的禁用与 systemPrompt 的覆写要分开对待：state.tools 在 prompt() 内【不被还原】，故「写 state.tools=[] + finally/agent_end 恢复」可靠；但若你改用官方 setActiveToolsByName() 来禁工具，它会顺带 _rebuildSystemPrompt 把 state.systemPrompt 重置为 _baseSystemPrompt（agent-session.js:554-555），与「同时想覆写 systemPrompt」相冲突——二者别混用，systemPrompt 仍只能靠 before_agent_start。
- _baseSystemPrompt / _baseSystemPromptOptions / _toolRegistry / _rebuildSystemPrompt 全是 private（agent-session.js:113-114、621），外部代码不能直接调；只能经 public 的 setActiveToolsByName / getActiveToolNames / get systemPrompt / get state / session.agent.state 间接操作。
- 恢复 tools 时要保存的是【数组引用】savedTools=session.agent.state.tools；setter 赋值会复制顶层数组（types.d.ts 注释），所以保存后再 state.tools=[] 不会就地改坏 savedTools——可安全在 finally 写回。沿用 agent.ts 既有做法即可。
- WS（流式）路径用 session.subscribe 监听整轮结束事件 agent_end 来触发恢复（与现有 agent.ts:163-167 在裸 Agent 上监听 agent_end 同构）；注意是 agent_end（整轮），不是 message_end（子轮，内核一轮可能多次）。AgentSession 的 subscribe 回调类型是 AgentSessionEvent，其中保留了 agent_end（agent-session.d.ts:40-46）。
- 若用 createAgentSession 的 noTools/tools/excludeTools（sdk.d.ts:30-46），那是【会话级一次性】门控，不随轮变化，满足不了 run*/post* 的「这一轮禁、其它轮开」需求——别把它当每轮开关用。

**待核实（实现期）**
- before_agent_start 的 extension 注册落点尚未在本次调研中读源确认：现有 codingSession.ts 还是脚手架（仅探测依赖即回落 core），未真正 createAgentSession；需后续读 sdk.js 的 createAgentSession 装配链 + extensions/index.d.ts 的 defineExtension/pi.on("before_agent_start") 具体 API 形态与如何把自定义 extension 喂进 resourceLoader/customTools，才能给出 extension 注册的精确代码（本回答用了伪代码占位）。
- 新内核是否仍向 WS 订阅者发出与旧裸 Agent 等价的 message_update（含 text_delta）以供 lastText 聚合，未在本轮逐字段核对 AgentSessionEvent 的 message_update 形状；postGenerate 真流式依赖它，迁移时需对照 extractDelta 的取值路径再确认一次。
- agent.ts 既有逻辑用 expandCommand 展开 /structure /crd 等模板，而新 AgentSession.prompt() 自带 _expandSkillCommand + expandPromptTemplate（agent-session.js:730-733，受 options.expandPromptTemplates 控制，默认 true）。两套展开是否冲突/重复（例如对 `/<kind>` 的处理）需在迁移时验证，避免双重展开或命令被内核当 extension command 拦截（prompt() line 707-713 对以 / 开头文本会先尝试 extension command）。

### 技能发现与会话生命周期（DefaultResourceLoader + SessionManager + AgentSession 的 dispose/abort/reload，对接现有 /v1/skills 与 Skill 字段）

**关键 API 事实**
- DefaultResourceLoader 构造：new DefaultResourceLoader(options: DefaultResourceLoaderOptions)，必填 {cwd:string, agentDir:string}；可选 settingsManager/eventBus、additionalSkillPaths:string[]、noSkills:boolean、skillsOverride 等。证据 resource-loader.d.ts:56-108,109-150。注意：构造函数不做 IO，必须随后 await loader.reload() 才能拿到技能（resource-loader.d.ts:47,173）。
- loader.getSkills() 返回 { skills: Skill[]; diagnostics: ResourceDiagnostic[] }（resource-loader.d.ts:26-29,152-155）。ResourceDiagnostic = {type:'warning'|'error'|'collision', message:string, path?:string, collision?:ResourceCollision}（diagnostics.d.ts:9-14）。
- loader.reload(): Promise<void>，重新扫描磁盘刷新 skills/prompts/themes/agentsFiles/systemPrompt（resource-loader.d.ts:47,173）。是「重新发现技能」的内核原生入口。
- 【关键字段差异】pi 的 Skill ≠ 现有 Skill。pi: { name:string; description:string; filePath:string; baseDir:string; sourceInfo:SourceInfo; disableModelInvocation:boolean }（skills.d.ts:9-16）。现有 src/skills/resourceLoader.ts 的 Skill: { name; description; disableModelInvocation; path; source; body }（resourceLoader.ts:9-20）。映射：pi.filePath→现有.path，pi.baseDir→现有.source；pi 无 body 字段（需自行 readFileSync(filePath) 再 stripFrontmatter 补 body），sourceInfo 现有契约不需要。
- /v1/skills 当前输出字段固定为 {name, description, disableModelInvocation, path, source}（server.ts:47-54，经 manager.listSkills().map）。要保持不变，必须把 pi.Skill 映射成这五个字段（filePath→path, baseDir→source）。
- 技能发现规则（pi loadSkillsFromDir，skills.d.ts:27-35）：目录含 SKILL.md 即视为技能根且不再向下递归；否则加载该根的直接 .md 子文件；并递归子目录找 SKILL.md。比现有 src 实现（仅 <root>/<name>/SKILL.md 一层，resourceLoader.ts:23-56）更宽松——同一份 .pi/skills 经 pi 发现的结果可能多于现有实现。
- SessionManager.inMemory(cwd?: string): SessionManager —— 存在，创建无文件持久化的内存会话（session-manager.d.ts:308-309）。离线/无盘场景用它。另有 SessionManager.create(cwd, sessionDir?, options?)（session-manager.d.ts:294）落盘版。
- createAgentSession(options?: CreateAgentSessionOptions): Promise<{session:AgentSession; extensionsResult; modelFallbackMessage?}>（sdk.d.ts:59-66,108）。关键可选项：cwd、agentDir、resourceLoader?(省略则内部自建 DefaultResourceLoader)、sessionManager?(默认 SessionManager.create(cwd))、modelRegistry?、model?、tools?:string[]、customTools?:ToolDefinition[]、noTools?:'all'|'builtin'、excludeTools?:string[]（sdk.d.ts:11-57,49-52）。
- AgentSession 生命周期方法（agent-session.d.ts）：abort():Promise<void> 中止当前操作并等待 idle（:402）；dispose():void 移除所有监听并断开 agent，完全结束会话时调用（:255-256）；reload():Promise<void> 重建工具注册表/运行时/系统提示（:482）。abort 与 dispose 都无参。
- AgentSession 暴露 get resourceLoader(): ResourceLoader（agent-session.d.ts:398）。故拿到 session 后可 session.resourceLoader.getSkills() 取清单，无需另存 loader 引用。
- AgentSessionConfig.resourceLoader 为必填（agent-session.d.ts:90-91）；若走底层 new AgentSession(config) 而非 createAgentSession 工厂，必须自备 resourceLoader/modelRegistry/sessionManager/settingsManager。推荐用 createAgentSession 工厂，省去手装配。
- 现有 interrupt() 实现 = this.agent.abort()（agent.ts:365-367，pi-agent-core 的 Agent.abort）。迁到 coding 内核后对应 session.abort()（注意 pi 的是 async，返回 Promise<void>，需 await）。
- SettingsManager.create(cwd:string, agentDir?:string): SettingsManager（settings-manager.d.ts:132）；getAgentDir():string 返回 ~/.pi/agent（config.d.ts:72）。formatSkillsForPrompt(skills:Skill[]):string 用 XML 格式注入系统提示，自动排除 disableModelInvocation 技能（skills.d.ts:36-44）——对应现有 renderSkillsForPrompt（resourceLoader.ts:69-76），但格式不同（XML vs Markdown 列表）。

**用法草图**
```ts
// 目标：离线最小构造 coding 会话 + 发现 .pi/skills 技能 + 映射回现有 /v1/skills 字段。\n// 真实符号全部来自 @earendil-works/pi-coding-agent（index 顶层导出，index.d.ts:14-15,16,17,84）。\nimport {\n  createAgentSession, DefaultResourceLoader, SessionManager,\n  SettingsManager, getAgentDir,\n  type Skill as PiSkill, type ResourceLoader,\n} from \"@earendil-works/pi-coding-agent\";\nimport { stripFrontmatter } from \"@earendil-works/pi-coding-agent\"; // 补 body 用（index.d.ts:84）\nimport { readFileSync } from \"node:fs\";\nimport { join } from \"node:path\";\n\nconst PROJECT = join(process.cwd(), \"project\");\nconst AGENT_DIR = join(PROJECT, \".pi\"); // 项目级 .pi 作为 agentDir（与现有 SKILL_ROOTS=.pi/skills 对齐）\n\n// 1) 构造 + reload 资源加载器（构造不做 IO，必须 reload）。\nconst loader: ResourceLoader = new DefaultResourceLoader({\n  cwd: PROJECT,\n  agentDir: AGENT_DIR,\n  settingsManager: SettingsManager.create(PROJECT, AGENT_DIR),\n  noExtensions: true, noPromptTemplates: true, noThemes: true, // 只要技能，关其余发现\n});\nawait loader.reload(); // ← 真正扫描 .pi/skills\n\n// 2) 离线最小会话：内存 SessionManager，复用上面的 loader。\nconst { session } = await createAgentSession({\n  cwd: PROJECT,\n  agentDir: AGENT_DIR,\n  resourceLoader: loader,\n  sessionManager: SessionManager.inMemory(PROJECT), // 不落盘\n  customTools: [/* 现有 ToolDefinition 适配后的工具 */],\n  // model/modelRegistry 省略时走默认；离线无 key 时仅发现技能、不发起 LLM 调用即可\n});\n\n// 3) /v1/skills 字段保持不变：把 pi.Skill 映射成 {name,description,disableModelInvocation,path,source}。\nfunction toLegacySkill(s: PiSkill) {\n  return {\n    name: s.name,\n    description: s.description,\n    disableModelInvocation: s.disableModelInvocation,\n    path: s.filePath,   // pi.filePath → 现有 path\n    source: s.baseDir,  // pi.baseDir  → 现有 source\n    // 现有 Skill 还有 body 字段：若内部要用，自行补；/v1/skills 输出不含 body，可省。\n    // body: stripFrontmatter(readFileSync(s.filePath, \"utf8\")),\n  };\n}\nfunction listSkills() {\n  const { skills /*, diagnostics*/ } = session.resourceLoader.getSkills();\n  return skills.map(toLegacySkill);\n}\n\n// 4) interrupt = abort（注意 async，要 await）。\nasync function interrupt() { await session.abort(); }\n\n// 5) reloadSkills（skill_apply 写盘后热重载）= 先刷资源、再重建会话运行时。\nasync function reloadSkills() {\n  await session.resourceLoader.reload(); // 重新发现磁盘技能\n  await session.reload();                // 重建工具/系统提示（把新技能注入 systemPrompt）\n}\n\n// 6) 彻底结束会话（替代销毁）：\n//   session.dispose();  // 移除监听、断开 agent（agent-session.d.ts:255-256）
```

**坑/约束**
- 字段名不一致是最大坑：pi.Skill 用 filePath/baseDir/sourceInfo，现有 /v1/skills 用 path/source。直接把 pi.Skill 透传给 server.ts 的 .map（取 s.path/s.source）会得到 undefined。必须显式映射 filePath→path、baseDir→source（server.ts:47-54 vs skills.d.ts:9-16）。
- pi.Skill 没有 body 字段，而现有 Skill 接口有 body（resourceLoader.ts:9-20）。若内部逻辑依赖 body，需自行 readFileSync(filePath)+stripFrontmatter 补齐；但 /v1/skills 输出本就不含 body，对外契约不受影响。
- DefaultResourceLoader 构造函数不做磁盘扫描，getSkills() 在 reload() 前返回空。忘记 await loader.reload() 会导致 /v1/skills 永远空列表（resource-loader.d.ts:150,173）。
- 技能发现规则比现有实现宽松：pi 会加载技能根目录下的直接 .md 子文件、并递归子目录找 SKILL.md（skills.d.ts:27-35），而现有 src 只认 <root>/<name>/SKILL.md 单层（resourceLoader.ts:23-56）。切换内核后同一份 .pi/skills 发现到的技能数量可能变多，/v1/skills 输出会变化——回归对比要注意。
- session.abort() 是 async（Promise<void>），现有 interrupt 里 this.agent.abort() 是同步直接调用（agent.ts:366）。迁移时 interrupt() 内必须 await session.abort()，否则中止未完成就返回。
- systemPrompt 注入格式不同：pi 的 formatSkillsForPrompt 用 XML（Agent Skills 标准，skills.d.ts:36-44），现有 renderSkillsForPrompt 用 Markdown 列表 + 中文标题「## 可用技能」（resourceLoader.ts:69-76）。若改用 createAgentSession 让内核自动注入，systemPrompt 文本会变（影响双跑 sha256 一致性 / 提示词基线）。
- reloadSkills 需要两步：loader/session.resourceLoader.reload() 只刷新发现结果，不会自动把新技能重注入正在运行的系统提示；要 systemPrompt 生效需再调 session.reload()（agent-session.d.ts:482）。现有 agent.ts 的 reloadSkills 是手动重算 defaultSystemPrompt（agent.ts:357-361），语义对应这两步。
- createAgentSession 省略 resourceLoader 时内部会自建 DefaultResourceLoader（sdk.d.ts:49），但那样就拿不到 loader 引用做独立 reload——不过可改用 session.resourceLoader getter（agent-session.d.ts:398）规避。若要对 loader 做 additionalSkillPaths/skillsOverride 定制，则必须显式传入自建 loader。
- createAgentSession 默认 sessionManager 是 SessionManager.create(cwd)（落盘到 ~/.pi/agent/sessions），离线/CI 想零文件副作用必须显式传 SessionManager.inMemory()（sdk.d.ts:51-52 + session-manager.d.ts:308）。

**待核实（实现期）**
- 现有 src/skills/resourceLoader.ts 的 Skill.body 字段是否被业务真实消费（如 skill 工具展开 / postGenerate 注入）？需 grep 确认；若被用，切到 pi.Skill（无 body）后必须补 readFileSync+stripFrontmatter，否则功能回退。本次未排查 src 全量调用点。
- 离线无 LLM API key 时，createAgentSession 是否会因 model/modelRegistry 解析失败而抛错（仅想用它发现技能、不跑对话的场景）？sdk.d.ts 注释示例均带 model，但未声明「无 model 也能构造」。需在装好依赖的环境实测 createAgentSession({resourceLoader, sessionManager:inMemory()}) 不报错——当前沙箱无法运行验证。
- createAgentSession 默认会启用内置工具 read/bash/edit/write（sdk.d.ts:37-44 noTools 说明）。现有 agent 只挂业务工具集（allTools，agent.ts:121）。迁移时是否要 noTools:'builtin' + 仅经 customTools 注入业务工具，以免内核内置 bash/edit 越权写盘（与 pathGuard 受保护路径铁律冲突）？属设计决策，未在本区域定论。
- pi 的 SourceInfo 具体形状（skills.d.ts 引自 source-info.ts）未读；若未来 /v1/skills 想暴露技能来源类型（项目级/全局/扩展），需要它，本次未展开。

### createAgentSession 装配清单（options 草案 + result.session → 12 方法映射）

**关键 API 事实**
- 签名（sdk.d.ts:108）：export declare function createAgentSession(options?: CreateAgentSessionOptions): Promise<CreateAgentSessionResult>；CreateAgentSessionResult = { session: AgentSession; extensionsResult; modelFallbackMessage? }（sdk.d.ts:59-66）。顶层导出（pi-coding-agent/dist/index.d.ts:16）含 createAgentSession，配套导出 AuthStorage(:4)/ModelRegistry(:11)/SessionManager(:17)/SettingsManager(:18)/DefaultResourceLoader(:15)/defineTool+createExtensionRuntime(:8)/getAgentDir(:2)。
- CreateAgentSessionOptions 全字段（sdk.d.ts:11-57）：cwd?(:13 默认 process.cwd())、agentDir?(:15 默认 ~/.pi/agent)、authStorage?(:17)、modelRegistry?(:19)、model?: Model<any>(:21)、thinkingLevel?: ThinkingLevel(:23)、scopedModels?(:25)、noTools?: "all"|"builtin"(:36)、tools?: string[]（allowlist，:44）、excludeTools?: string[]（denylist，:46）、customTools?: ToolDefinition[](:48)、resourceLoader?(:50)、sessionManager?(:52)、settingsManager?(:54)、sessionStartEvent?: SessionStartEvent(:56)。注意没有 noTools 之外的 'noTools' 别名，没有 excludeTools 之外别名；问题里的 'excludeTools/noTools' 名字正确。
- 模型按值直传，不必入注册表：sdk.js:108 `let model = options.model;` 原样采用；仅当未传 model 时才走 findInitialModel（sdk.js:121-137，查 settings 默认 provider/model）。我们 buildModel() 造的自定义 DeepSeek（provider="deepseek", api="openai-completions", baseUrl=https://api.deepseek.com）作为 options.model 直接用，无需在 ModelRegistry 里注册该模型。
- API Key 不再由我们提供 getApiKey/streamFn——SDK 自己装 streamFn（sdk.js:201-219）：内部 `const auth = await modelRegistry.getApiKeyAndHeaders(model); if(!auth.ok) throw; return streamSimple(model, context, {...options, apiKey: auth.apiKey, headers...})`。即 streamFn 固定为 pi-ai 的 streamSimple，apiKey 由 ModelRegistry→AuthStorage 解析。
- Key 解析链：ModelRegistry.getApiKeyAndHeaders(model)（model-registry.js:569-584）→ authStorage.getApiKey(model.provider,{includeFallback:false})；找不到返回 {ok:false, error:`No API key found for "deepseek"`}。AuthStorage.getApiKey 优先级（auth-storage.js:380-432）：1) runtimeOverrides（:382-383 setRuntimeApiKey 设的）2) auth.json 存储 3) OAuth 4) 环境变量 getEnvApiKey（deepseek→DEEPSEEK_API_KEY，pi-ai/dist/env-api-keys.js:98）5) fallbackResolver（includeFallback!==false 时）。
- prompt() 非流式发送前会做 hasConfiguredAuth 预检（agent-session.js:755）：`if(!this._modelRegistry.hasConfiguredAuth(this.model)) throw formatNoApiKeyFoundMessage(provider)`。hasConfiguredAuth→getProviderAuthStatus→authStorage.getAuthStatus→hasAuth(provider)，hasAuth 第一条就是 `if(this.runtimeOverrides.has(provider)) return true`（auth-storage.js:273-274）。故 setRuntimeApiKey("deepseek", key) 同时满足预检与实际取 key。
- AuthStorage 构造：AuthStorage.create(authPath?)（auth-storage.d.ts:56，文件型）或 AuthStorage.inMemory(data?)（:58）。setRuntimeApiKey(provider, apiKey)（:63，不落盘）。ModelRegistry：ModelRegistry.create(authStorage, modelsJsonPath?)（model-registry.d.ts:29）或 ModelRegistry.inMemory(authStorage)（:30，无 models.json，仅内置模型）。
- SessionManager（session-manager 导出于 index.d.ts:17）：.inMemory(cwd?)（无持久化，例 11/12 用）、.create(cwd, sessionDir?)（新建持久会话）、.continueRecent(cwd)、.open(path)、静态 .list(cwd)。我们当前每会话 in-process，对应 SessionManager.inMemory(cwd)。
- ResourceLoader 两条路（resource-loader.d.ts）：(A) new DefaultResourceLoader({cwd, agentDir, settingsManager?, additionalSkillPaths?, additionalExtensionPaths?, extensionFactories?, systemPrompt?, appendSystemPrompt?, noSkills?...}:56-108) 后 await loader.reload()（例06）——原生发现 .pi/skills 与 .pi/extensions；(B) 手写实现 ResourceLoader 接口（例12，9 个方法：getExtensions/getSkills/getPrompts/getThemes/getAgentsFiles/getSystemPrompt/getAppendSystemPrompt/extendResources/reload）。systemPrompt 由 resourceLoader.getSystemPrompt() 提供，不是 options 字段。
- customTools 元素类型 ToolDefinition（extensions/types.d.ts:328-359）：{ name; label; description; promptSnippet?; promptGuidelines?; parameters: TSchema(TypeBox，裸包 typebox 的 Type); renderShell?; prepareArguments?; executionMode?: "sequential"|"parallel"; execute(toolCallId, params, signal, onUpdate, ctx: ExtensionContext): Promise<AgentToolResult> }。可用 defineTool(...)（:368）保留泛型推断。ExtensionContext（types.d.ts:207+）含 ui/cwd/sessionManager/modelRegistry/model/isIdle()/signal/abort()/getSystemPrompt() 等，但**不含对 AgentSession 的引用**。
- AgentSession 公开方法（agent-session.d.ts:162-601，对应我们 12 方法的底座）：subscribe(listener:(e:AgentSessionEvent)=>void):()=>void(:240)、dispose()(:256)、get state(:258)、get model/thinkingLevel/isStreaming/systemPrompt(:259-266)、prompt(text, options?:PromptOptions):Promise<void>(:326)、steer/followUp(:342/:350)、sendUserMessage(:380)、abort():Promise<void>(:402)、setModel(:409)、setThinkingLevel(:424)、getActiveToolNames():string[](:273)、setActiveToolsByName(names:string[]):void(:285)、getAllTools()(:277)、get messages(:289)、get sessionId/sessionFile(:295-297)、reload():Promise<void>(:482)、getLastAssistantText():string|undefined(:591)。
- subscribe 事件流（agent-session.d.ts:40-79 AgentSessionEvent）= 核心 AgentEvent ∪ {agent_end(含 messages+willRetry)、queue_update、compaction_start/end、session_info_changed、thinking_level_changed、auto_retry_start/end}。逐 token 文本：event.type==="message_update" 时 event.assistantMessageEvent.type==="text_delta" 取 .delta（例01/02/06/12 一致，types.d.ts:507-512 MessageUpdateEvent= {message, assistantMessageEvent}）。工具：tool_execution_start{toolCallId,toolName,args}(:518-523)、tool_execution_end{toolCallId,toolName,result,isError}(:533-539)。整轮结束：agent_end{messages}(:484-487)。
- PromptOptions（agent-session.d.ts:124-135）：expandPromptTemplates?(默认 true)、images?、streamingBehavior?: "steer"|"followUp"（流式中必填，否则 prompt 抛错 agent-session.js:737-738）、source?。非流式时若 isStreaming 为 true 而未给 streamingBehavior 即 throw。
- pi-ai 实际导出名（核对）：getModel(provider, modelId)（pi-ai/dist/models.d.ts:6）、streamSimple(model, context, options?)（stream.d.ts:6）、registerBuiltInApiProviders():void（providers/register-builtins.d.ts:32）、Type/Static/TSchema 来自裸包 typebox（index.d.ts:1-2）。

**用法草图**
```ts
// ========== 我们要传给 createAgentSession 的 options 清单（草案）==========
// 文件建议：src/kernel/codingSession.ts，重写 buildCodingAgent() 返回实现 IAgentSession 的类。
// 依赖真实导出（全部经核对）：
import {
  createAgentSession, AuthStorage, ModelRegistry, SessionManager,
  SettingsManager, DefaultResourceLoader, defineTool, getAgentDir,
  type ToolDefinition, type AgentSession,
} from "@earendil-works/pi-coding-agent";
import { join } from "node:path";
import { buildModel, getApiKey } from "../model.js"; // 复用现有 DeepSeek 工厂

const PROJECT  = join(process.cwd(), "project");
const AGENT_DIR = join(PROJECT, ".pi");

async function makeCodingSession(id: string): Promise<AgentSession> {
  // 1) AuthStorage：内存即可（key 仅内存，铁律#不落盘）。把 DeepSeek key 注入运行时覆盖。
  const authStorage = AuthStorage.inMemory();
  authStorage.setRuntimeApiKey("deepseek", getApiKey()); // 关键！否则 prompt 预检 hasConfiguredAuth 失败
  // 2) ModelRegistry：inMemory（不需要 models.json；模型按值直传）。绑定上面的 authStorage 以解析 key。
  const modelRegistry = ModelRegistry.inMemory(authStorage);
  // 3) model：直接用我们造的自定义 DeepSeek（provider=deepseek, api=openai-completions）。
  const model = buildModel(); // 无需 getModel()，自定义 provider 不在内置表
  // 4) resourceLoader：用 DefaultResourceLoader 接管「技能发现」原生能力（.pi/skills），
  //    systemPrompt 经它的 getSystemPrompt() 提供（不是 options 字段）。
  const resourceLoader = new DefaultResourceLoader({
    cwd: PROJECT,
    agentDir: AGENT_DIR,
    // systemPrompt: 读 project/SYSTEM.md（替代旧 readProject("SYSTEM.md")）
    systemPrompt: readSystemMd(),
    // 若暂不接原生扩展：noExtensions:true; 若要原生技能发现：默认即扫描 .pi/skills
  });
  await resourceLoader.reload(); // 必须！否则资源未加载

  const { session } = await createAgentSession({
    cwd: PROJECT,            // 项目级发现根 + 内置工具的 cwd
    agentDir: AGENT_DIR,     // ~/.pi 之外的全局目录改指 project/.pi
    model,                   // 自定义 DeepSeek，按值直传
    thinkingLevel: "off",    // 对齐现有 D4 确定性（关思考）
    authStorage,             // 解析 deepseek key
    modelRegistry,           // getApiKeyAndHeaders 走它
    resourceLoader,          // 技能/systemPrompt 来源
    sessionManager: SessionManager.inMemory(PROJECT), // in-process 多会话，无持久
    // 工具策略（对齐现有 allTools / SENSITIVE）：
    //   方案①最贴近现状：noTools:"all" 关掉内置 read/bash/edit/write，再用 customTools 注入业务工具；
    //   方案②保留内置 + 业务工具：tools:["read","bash",...] 白名单 或 excludeTools 黑名单。
    noTools: "all",          // 现有 runRequirement/postGenerate 本就清空 tools，纯文本任务
    customTools: buildCustomTools(),  // parseMaterial/artifactWrite/delegate/stageGate/skill… + emitStructure
    // excludeTools: [...],   // 如保留内置时再用
    // sessionStartEvent: 省略，走默认；接原生扩展运行时才需要
  });
  return session;
}

// ========== 自定义工具：结构化结果回填（替代旧 lastStructured / setStructured）==========
// 关键：ToolDefinition.execute 的 ctx(ExtensionContext) 不含 AgentSession 引用，
// 故结构化结果必须经「闭包 ref」回流，而非 ctx。
function buildCustomTools(structRef: { value: Record<string, unknown> | null }): ToolDefinition[] {
  const emitStructure = defineTool({
    name: "emit_structure", label: "Emit Structure",
    description: "回填资料结构化 JSON 结果",
    parameters: Type.Object({ data: Type.Any() }), // typebox 裸包
    execute: async (_id, params) => {
      structRef.value = params.data as Record<string, unknown>;
      return { content: [{ type: "text", text: "ok" }], details: {} };
    },
  });
  return [emitStructure /*, parseMaterial, artifactWrite, delegate, stageGate, ... */];
}

// ========== result.session → 我们 12 个 IAgentSession 方法的对应 ==========
// (1) subscribe(fn: Listener)  ← session.subscribe(ev => map(ev)→WsEvent)
//     映射沿用现有 extractDelta：
//       ev.type==="message_update" && ev.assistantMessageEvent.type==="text_delta" → {message.delta, ev.assistantMessageEvent.delta}
//       ev.type==="tool_execution_start" → {tool.call, tool:ev.toolName, status:"running"}
//       ev.type==="tool_execution_end"   → {tool.call, tool:ev.toolName, status:ev.isError?"error":"ok"}
//       ev.type==="agent_end"            → {message.end}  // 整轮结束，触发 pendingRestore
// (2) resolveHitl(...)  ← 仍是我们自管的 Map<reqId, resolver>（HITL 不是内核能力，由 customTools 内 await 触发）
// (3) runStructure(text, override?)  ← 设 structRef.value=null; (可选 session.setActiveToolsByName(["emit_structure"]));
//       若 override：用「带 systemPromptOverride 的临时 resourceLoader」重建会话，或经 resourceLoader 改 systemPrompt 后 session.reload();
//       await session.prompt(`/structure\n${text}`); 等 agent_end; 读 structRef.value ?? {_raw:lastText}
// (4) runRequirement(kind, upstream, override?) ← await session.prompt(expandCommand(`/${kind}\n${upstream}`)); 聚合 lastText
// (5) post(content)               ← void session.prompt(expandCommand(content))  // 流式中需 streamingBehavior
// (6) postGenerate(kind, up, sys?) ← 临时改 systemPrompt（见下 gotcha）后 void session.prompt(...)，agent_end 恢复
// (7) postEdit(doc, instr, sys?)  ← 同 postGenerate，prompt = 当前文档+指令
// (8) postBeautify(draft)         ← 临时 systemPrompt=提示词工程师；void session.prompt(draft)
// (9) runBeautify(draft)          ← 同上但 await + 聚合 lastText
// (10) setStructured(s)           ← structRef.value = s
// (11) listSkills()/reloadSkills()← resourceLoader.getSkills().skills；reload：await resourceLoader.reload() + session.reload()
// (12) interrupt()                ← await session.abort()
// 释放：会话销毁时 session.dispose()
// lastText 聚合：仍在 subscribe 的 message_update text_delta 累加（与现有 agent.ts 完全一致）。
```

**坑/约束**
- 不要再传 streamFn/getApiKey/convertToLlm：createAgentSession 自己装 streamFn=streamSimple（sdk.js:201-219）并用 convertToLlm 包装。现有 model.ts 的 streamFn/getApiKey 导出在 coding 内核下不再喂给内核——只 buildModel() 还用。但 DeepSeek key 必须改走 authStorage.setRuntimeApiKey("deepseek", getApiKey())，否则 prompt() 预检（agent-session.js:755 hasConfiguredAuth）直接抛 'No API key found for deepseek'。环境变量名也对不上（内核认 DEEPSEEK_API_KEY，我们的是 LLM_API_KEY），所以不能指望 env 兜底。
- tools 不能再用 agent.state.tools=[] 直接清空：AgentSession 把工具封装在私有注册表，公开 API 是 setActiveToolsByName(names)（agent-session.d.ts:285）与构造期 options.tools/noTools/excludeTools。现有 runStructure/runRequirement/postGenerate 里 `this.agent.state.tools=[]/savedTools` 这套必须改写为 setActiveToolsByName([]) ↔ setActiveToolsByName(savedNames)（先 getActiveToolNames() 存档）。或干脆构造期 noTools:"all"，纯文本任务永不开工具。
- systemPrompt 不是 options 字段也不能跑时直改：现有 agent.ts 大量 `this.agent.state.systemPrompt = override`（runStructure/runRequirement/postGenerate/postEdit/beautify）。内核里 systemPrompt 由 resourceLoader.getSystemPrompt() 决定 + getAllTools 重建（agent-session 内部 _rebuildSystemPrompt）。临时覆写 systemPrompt 没有公开 setter。两条路：①每种「人设」用不同 resourceLoader.systemPrompt 重建会话（重，但干净）；②让 DefaultResourceLoader 的 systemPrompt 可变 + 调 session.reload() 生效（reload 见 :482）。这是迁移最大的语义缺口，需在 Phase 细化里定方案，勿想当然沿用 state 直改。
- 结构化结果回流路径变了：旧 setStructured/lastStructured 由工具 emit 回填到 session 实例字段。新内核 customTools.execute 的 ctx 是 ExtensionContext（types.d.ts:207+），**没有 session/setStructured 句柄**。必须用闭包 ref（在 buildCustomTools 外层持有 {value:null}，execute 写它，runStructure 读它）。
- 流式中再调 prompt 必须带 streamingBehavior：post()/postGenerate() 现在是 void prompt(...)（不等待）。若上一轮还在 streaming，prompt() 会抛 'Agent is already processing'（agent-session.js:737-738）。WS 路径要么确保串行，要么 prompt(text,{streamingBehavior:"followUp"})。现有 core 版 agent.prompt 无此限制，迁移后要补。
- resourceLoader 必须先 await reload() 再 createAgentSession（例06/12 都这样）。漏掉则技能/扩展/systemPrompt 全空。
- agentDir 默认是 ~/.pi/agent（sdk.d.ts:15）。我们要的是 project/.pi。务必显式传 agentDir=join(project,'.pi')，否则 auth.json/models.json/扩展发现都落到用户家目录，与现有 SKILL_ROOTS=[project/.pi/skills] 不一致。
- thinkingLevel 会被 clampThinkingLevel 夹取（sdk.js:154）。我们 buildModel() reasoning:false，传 'off' 安全；但若换 reasoning 模型，'off' 可能被夹成模型最小档，需用 supportsThinking()/getAvailableThinkingLevels() 核对。
- subscribe 的事件联合体比 core 多（queue_update/compaction_*/auto_retry_* 等，agent-session.d.ts:40-79）。switch 的 default 分支要保持忽略，不要 assert 穷尽，否则 TS 编译或运行期遇到新事件类型报错。
- dispose() 必须在会话销毁时调用（移除监听 + 断开 agent，agent-session.d.ts:256）。现有 AgentManager 用 Map 持有会话却无销毁钩子，迁移时应在 reload()/替换会话处补 oldSession.dispose()，避免监听泄漏。

**待核实（实现期）**
- systemPrompt 临时覆写的落地方案未决（最关键）：现有 5 个方法（runStructure/runRequirement/postGenerate/postEdit/runBeautify）靠跑时改 agent.state.systemPrompt + finally 恢复。内核无此 setter。是『每种人设建一个会话/重建』还是『可变 DefaultResourceLoader.systemPrompt + session.reload()』？reload() 是否足够轻量可在每次请求前调、会不会清空消息历史？需读 agent-session.js reload()/_rebuildSystemPrompt 与 SettingsManager 验证后定。本轮未深挖 reload 的副作用。
- FORMAT_HINT/editorPersona 这类『在 systemPrompt 末尾追加一段』是否可用 resourceLoader.getAppendSystemPrompt()（返回 string[]，resource-loader.d.ts:45）或 DefaultResourceLoaderOptions.appendSystemPrompt（:72）更优雅地实现，而非拼字符串？需确认 appendSystemPrompt 的拼接时机与是否随 reload 动态生效。
- HITL 拦截在内核里挂哪：现有 core 用 Agent 构造期 beforeToolCall/afterToolCall（pi-agent-core）。coding 内核 createAgentSession 不暴露 before/afterToolCall。需确认是改用 extension 的 pi.on('tool_call', h=>({block,reason}))（types.d.ts:806 区域 ToolCallEvent）经 resourceLoader.extensionFactories 注入，还是在每个 customTool.execute 内部自行 await requestHitl。本轮未读 extension tool_call 拦截的 block 返回契约细节。
- pathGuard/redact/audit/customCompaction 四个 hooks 的迁移落点未定：customCompaction 对应 SettingsManager.compaction 设置或 extension 的 session_before_compact（types.d.ts 有 SessionBeforeCompactEvent），pathGuard/redact/audit 对应 tool_call/tool_result extension 钩子。需要单独一轮调研 ExtensionAPI 的 on() 事件清单与返回值语义。
- SessionManager.inMemory(cwd) 是否影响『多轮对话上下文累积』：现有每个 sessionId 长驻一个会话累积历史。inMemory 不持久但进程内 state.messages 仍累积（例11 inMemory 也能 prompt）。需确认与现有 AgentManager 的会话生命周期语义一致，以及是否需要 SessionManager.create 做持久。
- model.ts 的 ensureProviders()/registerBuiltInApiProviders() 在 coding 内核下是否仍需手动调：SDK 内部 streamSimple 是否已自注册 openai-completions provider，还是仍需我们先 registerBuiltInApiProviders()。本轮未在 sdk.js/agent-session.js 找到内核侧主动调用 registerBuiltInApiProviders 的证据，存疑，需在联调环境实测一次 DeepSeek 出字验证。

