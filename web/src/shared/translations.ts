import { fictionalPrompt } from "../features/matter-proposals/prompt";
import { applicationChinese } from "../app/translations";
import { reviewChinese } from "../features/review/translations";
export const chinese: Record<string, string> = {
  ...applicationChinese,
  ...reviewChinese,
  Settlor: "设立人",
  Trustee: "受托人",
  Beneficiary: "受益人",
  "Parent of": "父母关系",
  "Spouse of": "配偶关系",
  "Sibling of": "兄弟姐妹关系",
  "Graph legend": "图谱图例",
  "Trust role": "信托角色",
  "Parent to child": "父母至子女",
  "Spouse or sibling": "配偶或兄弟姐妹",
  "Drag to pan. Use the controls to zoom, or select a connector label to inspect Evidence.":
    "拖动以平移，使用控件缩放，或选择连线标签以查看证据。",

  "Skip to content": "跳至内容",
  "Working Atlas": "工作图谱",
  "Practitioner application": "执业工作区",
  Matters: "事项",
  "New proposal": "新建提案",
  "Synthetic environment": "合成资料环境",
  "Fictional material. Real review workflow.": "虚构资料，完整审阅流程。",
  Language: "语言",
  Menu: "菜单",
  "Review workspace": "审阅工作区",
  "Matter ledger": "事项台账",
  "Evidence-led review": "以证据为依据的审阅",
  "Synthetic or fictional material only. Do not upload real client or personal information.":
    "仅限合成或虚构资料。请勿上传真实客户或个人信息。",
  "Page not found": "未找到页面",
  "Back to Matters": "返回事项",
  "Account menu": "账户菜单",
  Account: "账户",
  "Public showcase": "公开演示",
  "Signing out…": "正在退出…",
  "Sign out": "退出登录",
  "Your relationships, grounded in their sources.":
    "以来源资料为依据，审阅关系。",
  "Review": "审阅",
  "Review proposals": "审阅提案",
  "Review, 1 proposal awaiting confirmation": "审阅，1 项提案等待确认",
  "Review, {count} proposals awaiting confirmation": "审阅，{count} 项提案等待确认",
  "Back to Review": "返回审阅",
  "Search proposals": "搜索提案",
  "{count} accepted": "{count} 项已确认",
  "{count} awaiting confirmation": "{count} 项等待确认",
  "{shown} of {total}": "{total} 项中显示 {shown} 项",
  "This proposal may have been confirmed or discarded. Return to Review to see what is still awaiting confirmation.":
    "此提案可能已确认或丢弃。请返回审阅，查看仍在等待确认的提案。",
  "Search Matters": "搜索事项",
  "Reference or title": "编号或标题",
  "Search by reference or title": "按编号或标题搜索",
  "Awaiting confirmation": "等待确认",
  "Review the complete proposal before accepting it as current Matter state.":
    "请审阅完整提案，再将其确认为事项的当前状态。",
  Proposal: "提案",
  "No matching proposals.": "没有匹配的提案。",
  "No proposals awaiting confirmation.": "没有等待确认的提案。",
  "Accepted Matters": "已确认事项",
  "Revisit accepted relationships and the Evidence behind them.":
    "查看已确认的关系及其支持证据。",
  Current: "当前状态",
  "No matching Matters.": "没有匹配的事项。",
  "No accepted Matters yet. Start with a synthetic proposal.":
    "尚无已确认事项。请先创建合成资料提案。",
  "Proposals become current Matter state only after your explicit confirmation.":
    "提案只有经您明确确认后，才会成为事项的当前状态。",
  "Your session has expired": "登录会话已过期",
  "Sign in again to make changes. Matters and proposals remain publicly readable.":
    "重新登录以进行更改。事项和提案仍可公开阅读。",
  "Sign in": "登录",
  "This request was not allowed. Reload the page to restore your session.":
    "此请求未获允许。请重新加载页面以恢复会话。",
  "The request could not be completed. Check Matters before trying again.":
    "请求未能完成。请先查看事项，再重试。",
  "We could not load this workspace. Please try again.":
    "无法加载工作区。请重试。",
  "The outcome is unknown. Check Matters before repeating this action. Your entries are preserved.":
    "操作结果未知。再次操作前，请先查看事项。您的填写内容已保留。",
  "Available after: {time}": "可用时间：{time}",
  "Open existing record": "打开已有记录",
  "Try again": "重试",
  "Check Matters": "查看事项",
  "Loading workspace…": "正在加载工作区…",
  "Matter Proposal not found": "未找到事项提案",
  "Matter not found": "未找到事项",
  "This record may no longer be available. Return to Matters to check its current state.":
    "此记录可能已不可用。请返回事项查看当前状态。",
  "Close dialog": "关闭对话框",
  "Matter identity": "事项信息",
  "External Matter reference": "外部事项编号",
  "Use the reference from your existing Matter system.":
    "请使用现有事项管理系统中的编号。",
  "Matter title": "事项标题",
  "Source documents": "来源文档",
  "One to five text-layer PDFs. Up to 10 MiB combined, 50 pages per PDF and 100,000 extracted characters in total. Scanned and encrypted PDFs are unsupported.":
    "可上传一至五份含文本层的 PDF。总大小不超过 10 MiB，每份不超过 50 页，提取文本合计不超过 100,000 字符。不支持扫描件或加密 PDF。",
  "Add PDF sources": "添加 PDF 来源",
  "Choose PDF sources": "选择 PDF 来源",
  "Select synthetic or fictional documents only": "仅选择合成或虚构文档",
  "PDF sources": "PDF 来源",
  "Remove {filename}": "移除 {filename}",
  Remove: "移除",
  "Source {number} title": "来源 {number} 标题",
  "I confirm that this material is synthetic or fictional and contains no real confidential client information.":
    "我确认这些资料为合成或虚构资料，不含任何真实客户机密信息。",
  "Uploading and analysing…": "正在上传并分析…",
  "Check reference and retry": "检查编号并重试",
  "Retry analysis": "重新分析",
  "Upload and analyse": "上传并分析",
  "Experimental analysis": "实验性分析",
  "Use experimental analysis": "使用实验性分析",
  "Use standard analysis": "使用标准分析",
  "Could not check the analysis status.": "无法查询分析状态。",
  "Check status": "查询状态",
  "Cancel analysis": "取消分析",
  "Review proposal": "审查提案",
  "A successful analysis makes these synthetic Sources and the proposed graph visible to everyone who can access this app.": "分析成功后，所有能够访问此应用的人都可以查看这些合成来源和拟议关系图。",
  "Start experimental analysis": "开始实验性分析",
  "Find approved PDFs": "查找已批准的 PDF",
  "Finding approved PDFs…": "正在查找已批准的 PDF…",
  "Review the complete synthetic Drive folder before starting experimental analysis.": "开始实验性分析之前，请审核云端硬盘中的完整合成资料文件夹。",
  "Select all approved PDFs. The preview follows the frozen collection order.": "请选择所有已批准的 PDF。预览将沿用固定的资料顺序。",
  "Verifying approved Sources…": "正在核验已批准的来源…",
  "Review Sources again": "重新审核来源",
  "The approved Workspace collection could not be verified. Review the Sources again.": "无法核验已批准的工作区资料。请重新审核来源。",
  "Checking Sources": "正在检查来源",
  "Reading Sources": "正在读取来源",
  "Preparing relevant passages": "正在整理相关段落",
  "Reviewing relationship claims": "正在审查关系主张",
  "Building the graph": "正在构建关系图",
  "Saving Matter Proposal": "正在保存事项提案",
  "Cancellation requested": "已请求取消分析",
  "Analysis queued": "分析已排队",
  "Matter Proposal ready": "事项提案已就绪",
  "The analysis outcome needs an operator check": "分析结果需要操作人员核查",
  "Analysis cancelled": "分析已取消",
  "Analysis expired while waiting": "分析已在排队期间过期",
  "Analysis ended without a proposal": "分析已结束，未生成提案",
  "Checking analysis status": "正在查询分析状态",
  "Dense analysis is busy. Try again after a job completes.": "实验性分析任务已满。请等待任务完成后重试。",
  "You already have a Dense analysis in progress.": "您已有一项实验性分析任务正在进行。",
  "This intake request already has a different snapshot.": "此提交请求已关联另一份来源快照。",
  "The Dense analysis job could not be checked.": "无法查询实验性分析任务。",
  Cancel: "取消",
  "Keep this page open while the proposal is prepared. Do not submit again.":
    "提案准备期间请保持此页面打开。请勿重复提交。",
  "Your entries and selected PDFs are preserved. A retry checks for an existing reference before another analysis.":
    "您的填写内容和所选 PDF 已保留。重试时会先检查是否已存在相同编号，再进行分析。",
  "A proposal is saved only after analysis succeeds. Keep this page open during analysis.":
    "仅在分析成功后保存提案。分析期间请保持此页面打开。",
  "From source to review": "从来源到审阅",
  "Read together": "联合分析",
  "Text is acquired from every PDF and analysed together. Each source keeps its own title and Evidence.":
    "提取每份 PDF 的文本并共同分析。各来源保留独立标题及证据。",
  "Follow the Evidence": "查阅证据",
  "Inspect each proposed relationship beside the exact passage that supports it.":
    "对照准确的支持原文，审阅每条提议关系。",
  "Decide explicitly": "明确决定",
  "Confirm the complete proposal to create current Matter state, or discard it.":
    "确认完整提案以创建事项的当前状态，或放弃该提案。",
  "Need a fictional source?": "需要虚构来源示例？",
  "Select no more than five PDF documents.": "请选择不超过五份 PDF 文档。",
  "Select PDFs totalling no more than 10 MiB.":
    "请选择总大小不超过 10 MiB 的 PDF。",
  "Select a valid text-layer PDF.": "请选择有效的含文本层 PDF。",
  "Create a fictional source": "创建虚构来源",
  "Copy this prompt into an external AI assistant, then export its fictional document as a text-layer PDF.":
    "将此提示词复制到外部 AI 助手，然后将生成的虚构文档导出为含文本层 PDF。",
  "Copy prompt": "复制提示词",
  "Prompt copied.": "已复制提示词。",
  "Select and copy the prompt manually.": "请手动选中并复制提示词。",
  "Current Matter": "当前事项",
  "Matter Proposal": "事项提案",
  "Discard proposal": "放弃提案",
  "Confirm proposal": "确认提案",
  "Machine-proposed relationships. Review the Evidence before confirming the complete proposal.":
    "这些关系由机器提出。确认完整提案前，请审阅证据。",
  Relationships: "关系",
  Sources: "来源",
  "{entities} entities · {relationships} relationships":
    "{entities} 个实体 · {relationships} 条关系",
  "Relationship view": "关系视图",
  Graph: "图谱",
  List: "列表",
  "No relationships returned": "未返回任何关系",
  "The returned graph contains no relationships to inspect.":
    "返回的图谱中没有可供审阅的关系。",
  "Explore the returned relationships for this entity.":
    "查看此实体的已返回关系。",
  "View connected relationships": "查看关联关系",
  Evidence: "证据",
  "Inspect in source": "在来源中查看",
  "No Evidence was returned for this relationship.": "此关系未返回任何证据。",
  "Select a relationship to read its supporting Evidence.":
    "选择一条关系以阅读支持证据。",
  "Browse relationship list": "浏览关系列表",
  "Find relationship": "查找关系",
  "Find a person, trust or relationship": "查找人物、信托或关系",
  "Show all relationships": "显示所有关系",
  "No matching relationships.": "没有匹配的关系。",
  "Evidence {number} of {total}": "证据 {number} / {total}",
  "This Evidence item could not be found.": "未找到此证据。",
  "The Evidence source could not be found. Select a source to continue.":
    "未找到证据来源。请选择其他来源以继续。",
  "View in source": "在来源中查看",
  "Confirm the complete proposal?": "确认完整提案？",
  "Discard the complete proposal?": "放弃完整提案？",
  "This creates a Matter with the entire proposed graph as its professionally accepted current state.":
    "此操作将创建事项，完整提议图谱将成为经过专业审阅确认的当前状态。",
  "This removes the saved proposal and its sources. It will not create a Matter.":
    "此操作将删除已保存的提案及其来源，不会创建事项。",
  "{sources} sources · {relationships} relationships":
    "{sources} 份来源 · {relationships} 条关系",
  "Confirming…": "正在确认…",
  "Discarding…": "正在放弃…",
  "Confirm and create Matter": "确认并创建事项",
  "Discard entire proposal": "放弃完整提案",
  "Keep reviewing": "继续审阅",
  "Exact source text": "准确来源原文",
  "Back to relationship": "返回关系",
  "Choose source": "选择来源",
  "Source {number}": "来源 {number}",
  "The exact Evidence text could not be located in this source. No approximate highlight is shown.":
    "无法在此来源中定位证据的准确原文。不会显示近似高亮。",
  "No source text was returned.": "未返回来源原文。",
  "Active Evidence": "当前证据",
  "Select a relationship to locate its Evidence.": "选择一条关系以定位证据。",
  Trust: "信托",
  Person: "人物",
  "Relationship graph": "关系图谱",
  "Select a relationship to inspect its Evidence.": "选择一条关系以审阅证据。",
  "Select an entity to explore its relationships.":
    "选择一个实体以查看其关系。",
  "Graph controls": "图谱控制",
  "Zoom out": "缩小",
  "Zoom in": "放大",
  "Fit graph": "适应图谱",
  "parent of": "为其父母",
  "spouse of": "为其配偶",
  "sibling of": "为其兄弟姐妹",
  "settlor of": "为其设立人",
  "trustee of": "为其受托人",
  "beneficiary of": "为其受益人",
  "The confirmation outcome is unknown. Check Matters to see whether the Matter was created.":
    "确认结果未知。请查看事项是否已创建。",
  "The Matter could not be created. The proposal remains available. You may retry confirmation.":
    "无法创建事项。提案仍然可用，您可以重试确认。",
  "The stored proposal is invalid. It remains available for review or discard.":
    "已保存的提案无效。仍可审阅或放弃。",
  "Shared provider authorization is unavailable. No analysis was started.":
    "共享服务提供商授权不可用。未开始分析。",
  "The approved provider allowance is exhausted. No analysis was started.":
    "已批准的服务提供商额度已用尽。未开始分析。",
  "The provider outcome could not be retained. Contact the operator before retrying.":
    "无法保留服务提供商结果。重试前请联系运营方。",
  "This external Matter reference already exists.": "此外部事项编号已存在。",
  "No proposal was saved. You may retry the full analysis.":
    "未保存任何提案。您可以重试完整分析。",
  "No valid proposal was produced. Relationships or Evidence failed validation.":
    "未生成有效提案。关系或证据未通过验证。",
  "The outcome is unknown. Check the external reference before any new analysis.":
    "结果未知。再次分析前请检查外部事项编号。",
  "Proposal analysis is unavailable. Contact the operator.":
    "提案分析不可用。请联系运营方。",
  "The analysis allowance is exhausted.": "分析额度已用尽。",
  "The reference could not be checked. No analysis was started.":
    "无法检查事项编号。未开始分析。",
  "No valid proposal was produced. You may try a fresh analysis.":
    "未生成有效提案。您可以尝试重新分析。",
  "The analysis allowance could not be checked. No analysis was started.":
    "无法检查分析额度。未开始分析。",
  "Select an unencrypted text-layer PDF.": "请选择未加密的含文本层 PDF。",
  "Select a PDF containing no more than 50 pages.":
    "请选择不超过 50 页的 PDF。",
  "Select a PDF containing extractable text. OCR is unsupported.":
    "请选择包含可提取文本的 PDF。不支持 OCR。",
  "PDF text acquisition is unavailable. Retry with the same PDF.":
    "PDF 文本提取不可用。请使用同一 PDF 重试。",
  "Select PDFs with at most 100,000 extracted characters combined.":
    "请选择提取文本合计不超过 100,000 字符的 PDF。",
  "Supply between one and five Sources with distinct identifiers.":
    "请提供一至五份具有不同标识的来源。",
  "Enter a valid Matter reference and a distinct identifier and title for each Source.":
    "请输入有效的事项编号，并为每份来源提供不同的标识及标题。",
  "Matter Proposals could not be loaded.": "无法加载事项提案。",
  "The Matter Proposal could not be loaded.": "无法加载事项提案。",
  "The proposal could not be discarded. Reload to try again.":
    "无法放弃提案。请重新加载后重试。",
  "Supply each required text field once and one PDF per Source.":
    "每个必填文本字段仅需填写一次，每份来源对应一份 PDF。",
  "Confirm that the material is synthetic or fictional.":
    "请确认资料为合成或虚构资料。",
  "The connection was interrupted. Check the current state before trying again.":
    "连接中断。重试前请检查当前状态。",
  "Analysis could not finish. No proposal was saved.":
    "分析未能完成。未保存任何提案。",
  "Analysis is unavailable.": "分析不可用。",
  "No Matter was saved. Try again.": "未保存任何事项。请重试。",
  "Your session has expired. Sign in again to continue.":
    "登录会话已过期。请重新登录以继续。",
  "The proposal could not be discarded. Check Matters before retrying.":
    "无法放弃提案。重试前请先查看事项。",
  [fictionalPrompt]:
    "请创建一份逼真但完全虚构的私人客户来源文档，形式可以是会谈记录、客户电子邮件或信函。\n\n仅使用虚构人物和信托。在适合文档的语境中，自然描述父母、子女、配偶、兄弟姐妹、设立人、受托人或受益人等家庭和信托关系。\n\n不得包含任何真实的个人、客户、法律或机密信息。\n\n仅返回来源文档。将其导出为含文本层的 PDF。我将另外确认上传资料为合成或虚构资料。",
};
