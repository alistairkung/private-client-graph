import type { ComponentProps } from "react";
import type { Icon } from "../../shared/Icon";
import { useLocale } from "../../shared/locale";
export type EditorialPoint = {
  icon: ComponentProps<typeof Icon>["name"];
  title: string;
  text: string;
};

const en = {
  research: "Research",
  explore: "Explore a client Matter",
  headline: "Client relationships.\nUnderstood and evidenced.",
  intro:
    "Prepare for private-client meetings with a clearer understanding of family and trust relationships, grounded in the documents that support them.",
  handover: "Your colleague knows the Matter. The client expects you to as well.",
  handoverIntro: "Covering a colleague’s meeting means getting up to speed while carrying forward what your team already knows.",
  challenges: [
    {
      icon: "documents",
      title: "Fragmented information",
      text: "Family and trust relationships are scattered across attendance notes, correspondence and other Matter records.",
    },
    {
      icon: "clock",
      title: "Preparation pressure",
      text: "You need to establish unfamiliar client context before stepping into the meeting.",
    },
    {
      icon: "handshake",
      title: "Client confidence",
      text: "Clients expect continuity without having to repeat what they’ve already shared.",
    },
  ] satisfies EditorialPoint[],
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
  benefitsTitle: "Understand the Matter. Keep the Evidence.",
  benefits: [
    {
      icon: "network",
      title: "See the bigger picture",
      text: "Read family and trust relationships together in an interactive graph.",
    },
    {
      icon: "file-search",
      title: "Verify the context",
      text: "Trace each supported relationship to the exact passage in its Source.",
    },
    {
      icon: "people",
      title: "Support seamless handovers",
      text: "Establish client context before you take over the conversation.",
    },
    {
      icon: "review",
      title: "Retain professional judgement",
      text: "Assess the proposed structure and its Evidence before relying on it.",
    },
  ] satisfies EditorialPoint[],
  acceptance: "The decision stays with you.",
  acceptanceBody: "Review the complete Matter Proposal, then decide whether to confirm or discard it.",
  researchTitle: "The proof belongs in the open.",
  researchMethod: "Adversarial testing-led, evaluation-driven development",
  researchBody: "We test agentic designs on challenging synthetic Cases. Controlled experiments measure relationship correctness, documentary proof and resource use, and show where architectural changes help or cause regressions.",
  researchComparison: "Historical Benchmark v4 comparison of the Hackathon Baseline with full-context Hybrid Reconciliation. Two matched runs each covered the same 34 qualified Conditions.",
  researchFindings: [
    { label: "Agent Designs investigated", value: "14" },
    { label: "Qualified Conditions per run", value: "34" },
    { label: "Proof Completion", value: "+21.8", unit: "pp" },
    { label: "Multi-Source Coverage", value: "+30.2–30.5", unit: "pp" },
  ],
  researchNote: "The coverage range reflects unresolved semantic scoring of supporting passages.",
  researchLink: "Explore the Research Workbench",
  closing: "Explore a synthetic Matter.",
  openPrototype: "Open practitioner prototype",
  footer: "Private Client Graph",
  footerNote: "An Evidence-led research prototype.",
  active: "Selected relationship",
  locator: "Evidence identifier",
  exampleSource: "Source",
};
type Copy = Omit<typeof en, "challenges" | "benefits"> & {
  challenges: EditorialPoint[];
  benefits: EditorialPoint[];
};
const zh: Copy = {
  research: "研究",
  explore: "探索客户事务示例",
  headline: "客户关系。\n看得清，有据可查。",
  intro: "以相关文件为依据，更清晰地了解家庭与信托关系，为私人客户会谈做好准备。",
  handover: "同事熟悉这项事务，客户也期待您一样熟悉。",
  handoverIntro: "代同事出席客户会谈，既要迅速掌握事务背景，也要延续团队对客户已有的了解。",
  challenges: [
    {
      icon: "documents",
      title: "信息分散",
      text: "家庭与信托关系分散在会谈记录、往来函件及其他事务文件中。",
    },
    {
      icon: "clock",
      title: "准备时间紧",
      text: "您需要在出席会谈前掌握陌生的客户背景。",
    },
    {
      icon: "handshake",
      title: "客户信心",
      text: "客户期望团队顺畅交接，无需重复已经交代的情况。",
    },
  ],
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
  benefitsTitle: "了解事务，保留证据。",
  benefits: [
    {
      icon: "network",
      title: "纵览关系全貌",
      text: "在交互式关系图中一并查看家庭与信托关系。",
    },
    {
      icon: "file-search",
      title: "核查文件依据",
      text: "将每项有依据的关系追溯至支持该关系的文件原文。",
    },
    {
      icon: "people",
      title: "衔接同事的工作",
      text: "在接手客户会谈前掌握相关背景。",
    },
    {
      icon: "review",
      title: "保留专业判断",
      text: "先核查提议的关系结构及其证据，再决定是否采信。",
    },
  ],
  acceptance: "决定权在您手中。",
  acceptanceBody: "审阅完整的事务提案，然后决定确认还是丢弃。",
  researchTitle: "研究依据，公开可查。",
  researchMethod: "以对抗性测试为先导、由评测驱动的开发",
  researchBody: "我们用具有挑战性的合成案例测试智能体设计。通过受控实验衡量关系准确性、文件证据和资源消耗，找出哪些架构改动带来改进，哪些造成退步。",
  researchComparison: "Benchmark v4 历史对比涵盖 Hackathon Baseline 和全上下文 Hybrid Reconciliation。两次配对运行各覆盖同一组 34 项合格测试条件。",
  researchFindings: [
    { label: "研究涉及的智能体设计", value: "14" },
    { label: "每次运行纳入的测试条件", value: "34" },
    { label: "证据完备度", value: "+21.8", unit: "个百分点" },
    { label: "多来源覆盖率", value: "+30.2–30.5", unit: "个百分点" },
  ],
  researchNote: "覆盖率以区间表示，因为部分支持段落的语义评分尚未确定。",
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
