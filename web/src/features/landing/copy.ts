import { useLocale } from "../../shared/locale";
const en = {
  research: "Research",
  explore: "Explore a client Matter",
  headline: "Step into the meeting.\nStay connected to the client.",
  intro:
    "Understand unfamiliar family and trust structures before a client meeting, with every supported relationship traceable to its documentary Evidence.",
  handover: "Your colleague knows the Matter. The client expects you to as well.",
  handoverRecords:
    "You’re covering a colleague’s client meeting. Before you can discuss who is involved and how the trusts are arranged, you have to piece the picture together from attendance notes, correspondence and other Matter records.",
  handoverContinuity:
    "Clients expect the team to carry that context forward. Asking them to repeat what they’ve already shared can undermine their confidence in the team, even when the underlying work is sound.",
  boundary:
    "Synthetic or fictional material only. Do not upload real client or personal information.",
  example: "Explore the synthetic example",
  curated: "Curated synthetic example",
  curatedNote:
    "A curated synthetic example, not live analysis or a measured model result.",
  source: "Source fragment",
  sourceExcerpts: "Source excerpts",
  evidence: "Exact supporting Evidence",
  diagram: "Family and trust relationships",
  choose: "Choose a relationship to follow its Evidence.",
  loading: "Loading the synthetic example…",
  error:
    "The example could not be loaded. You can try again or open the full public demo.",
  retry: "Try again",
  fullDemo: "Explore public Matters",
  noClaims: "No relationships are available in this example.",
  missing:
    "The exact Evidence could not be located. Open the full demo to inspect the source.",
  acceptance: "The decision stays with you.",
  acceptanceBody:
    "PCG proposes a structure for professional review. A practitioner’s explicit confirmation makes the complete proposal the Matter’s current record.",
  benefits: [
    {
      title: "See the relationships",
      text: "Get a visual overview of family members, trustees, settlors and beneficiaries.",
    },
    {
      title: "Verify the context",
      text: "Select a proposed relationship to read the exact passage that supports it.",
    },
    {
      title: "Keep professional judgement",
      text: "Review the whole Matter Proposal and decide whether to confirm or discard it.",
    },
  ],
  researchTitle: "The proof belongs in the open.",
  researchBody:
    "We build synthetic test cases that expose failure modes, such as ambiguous names and Evidence spread across documents. We check relationships against known answers and measure how often the full proof is found, and how much Evidence is recovered when it spans several documents.",
  researchComparison:
    "Historical Benchmark v4 comparison of the Hackathon Baseline with full-context Hybrid Reconciliation across two matched runs, with 34 qualified synthetic test conditions per run.",
  researchFindings: [
    { label: "Proof Completion", change: "+21.8 percentage points" },
    { label: "Multi-Source Coverage", change: "+30.2–30.5 percentage points" },
  ],
  researchNote: "The coverage range reflects unresolved scoring of some supporting passages.",
  researchLink: "Explore the Research Workbench",
  closing: "Explore a synthetic Matter.",
  openPrototype: "Open practitioner prototype",
  footer: "Private Client Graph",
  footerNote: "An Evidence-led research prototype.",
  active: "Selected relationship",
  locator: "Evidence identifier",
  exampleSource: "Source",
};
type Copy = typeof en;
const zh: Copy = {
  research: "研究",
  explore: "探索客户事务示例",
  headline: "接手客户会谈，延续对客户的了解。",
  intro: "在会谈前了解陌生事务中的家庭与信托结构，并将每项有依据的关系追溯至文件原文。",
  handover: "同事熟悉这项事务，客户也期待您一样熟悉。",
  handoverRecords:
    "您要代同事出席客户会谈。为了弄清涉及哪些人、信托如何安排，您得先从会谈记录、往来函件及其他事务文件中拼凑出全貌。",
  handoverContinuity:
    "客户期待团队在交接时延续对事务的了解。即使相关工作已经妥善完成，请客户重复曾经交代的情况，也可能影响他们对团队的信心。",
  boundary: "仅限合成或虚构资料。请勿上传真实客户或个人信息。",
  example: "探索合成示例",
  curated: "精选合成示例",
  curatedNote: "由后端提供的理想示例，并非实时分析或模型评测结果。",
  source: "来源片段",
  sourceExcerpts: "来源摘录",
  evidence: "确切支持证据",
  diagram: "家庭与信托关系",
  choose: "选择一项关系，追溯其支持证据。",
  loading: "正在加载合成示例…",
  error: "无法加载示例。请重试或打开完整公开演示。",
  retry: "重试",
  fullDemo: "浏览公开事项",
  noClaims: "此示例没有可用关系。",
  missing: "无法定位确切证据。请打开完整演示以核查来源。",
  acceptance: "决定权在您手中。",
  acceptanceBody:
    "PCG 提出关系结构供专业审阅。只有实务人员明确确认，完整提案才会成为该事务的当前记录。",
  benefits: [
    {
      title: "看清各项关系",
      text: "通过关系图了解家庭成员、受托人、设立人和受益人。",
    },
    {
      title: "核查文件依据",
      text: "选择一项提议关系，查看支持该关系的确切原文。",
    },
    {
      title: "保留专业判断",
      text: "审阅完整的事务提案，并决定确认还是丢弃。",
    },
  ],
  researchTitle: "研究依据，公开可查。",
  researchBody:
    "我们用合成测试案例暴露容易出错的情形，例如姓名指代不清、证据分散在不同文件中。我们以已知答案核对关系，并衡量完整证据的找回比例，以及证据分布在多份文件时的找回程度。",
  researchComparison:
    "Benchmark v4 历史对比：将 Hackathon Baseline 与全上下文 Hybrid Reconciliation 进行比较，两次配对运行各有 34 个合成测试条件纳入评测。",
  researchFindings: [
    { label: "证据完备度（Proof Completion）", change: "提高 21.8 个百分点" },
    { label: "多来源覆盖率（Multi-Source Coverage）", change: "提高 30.2–30.5 个百分点" },
  ],
  researchNote: "覆盖率以区间表示，因为部分支持段落的评分尚未确定。",
  researchLink: "探索研究工作台",
  closing: "探索一项合成事务。",
  openPrototype: "打开实务原型",
  footer: "Private Client Graph",
  footerNote: "以证据为依据的研究原型。",
  active: "所选关系",
  locator: "证据标识",
  exampleSource: "来源",
};
export function useLandingCopy() {
  const { locale } = useLocale();
  return locale === "zh-CN" ? zh : en;
}
export const relationshipWords = {
  en: {
    parent_of: "parent of",
    spouse_of: "spouse of",
    sibling_of: "sibling of",
    settlor_of: "settlor of",
    trustee_of: "trustee of",
    beneficiary_of: "beneficiary of",
  },
  "zh-CN": {
    parent_of: "父母",
    spouse_of: "配偶",
    sibling_of: "手足",
    settlor_of: "设立人",
    trustee_of: "受托人",
    beneficiary_of: "受益人",
  },
};
