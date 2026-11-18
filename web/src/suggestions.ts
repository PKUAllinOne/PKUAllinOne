export interface Suggestion {
  category: string
  question: string
  description: string
}

// 首页示例问题（改编自数据域评测题库，按学生日常提问口吻表达）
export const SUGGESTIONS: Suggestion[] = [
  {
    category: '重修规则',
    question: '这门课过了但分数不太好看，想再修一遍刷分，可以申请重修吗？',
    description: '核对已及格课程的重修限制与成绩记载口径',
  },
  {
    category: '退课办理',
    question: '因病想退体育课，能直接在网上申请吗？具体怎么办理？',
    description: '梳理体育课手工退课流程、签字要求与受理窗口',
  },
  {
    category: '学籍规定',
    question: '保留入学资格期间，算已经有学籍了吗？',
    description: '查证学生手册与学籍管理规定中的具体条款',
  },
  {
    category: '课程试卷',
    question: '高等代数（I）有哪些往年试卷可以复习？',
    description: '检索共享站课程资料目录，列出已收录试卷与原站链接',
  },
  {
    category: '院系资料',
    question: '工学院的数学分析（一）有哪些期中试卷和复习资料？',
    description: '按院系与课程名称精准筛选课程资料条目',
  },
  {
    category: '边界演示',
    question: '数学分析（I）这门课有几学分，每周什么时候上课、是谁教的？',
    description: '当目录缺少学分、课表与教师字段时，查看助手如何诚实拒答',
  },
]
