export interface Suggestion {
  category: string
  question: string
  description: string
}

// 演示三问（与 eval/questions.jsonl 种子题一致）
export const SUGGESTIONS: Suggestion[] = [
  {
    category: '选课事务',
    question: '补退选怎么操作？',
    description: '查看补退选阶段、抽签规则与系统关闭时间',
  },
  {
    category: '边界演示',
    question: '北大哪家食堂最好吃？',
    description: '当知识库缺少依据时，了解助手如何诚实拒答',
  },
  {
    category: '流程指引',
    question: '大一下学期想退掉一门课，怎么办？',
    description: '梳理退课条件、办理入口与需要注意的时间节点',
  },
]
