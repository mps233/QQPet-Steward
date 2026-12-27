interface SchoolCourses {
  courses: Record<string, readonly [string, string]>
  /** 各学园 [短课, 长课] 常规时长（分钟）：初级 10/30、中级 20/60、高级 30/90、进修 45/135 */
  minutes: readonly [number, number]
}

// 只收录有出处的名字；按属性和档位查表，不能假定长课与短课的卡序相同。
// 课程名及核对来源见 docs/course-catalog.md。
const SCHOOL_COURSES: Record<string, SchoolCourses> = {
  初级学园: {
    courses: {
      力量: ['蹦蹦跳跳体能课', '田径运动课'],
      智力: ['看图识世界课', '世界地理课'],
      魅力: ['闪亮自我表达课', '演说表达课'],
    },
    minutes: [10, 30],
  },
  中级学园: {
    courses: {
      力量: ['障碍挑战课', '野外探险课'],
      智力: ['机器人拆解课', '星空观察课'],
      魅力: ['舞台表演课', '料理实验课'],
    },
    minutes: [20, 60],
  },
  高级学园: {
    courses: {
      力量: ['武术身法课', '力量觉醒课'],
      智力: ['爪爪算法课', '梦境编剧课'],
      魅力: ['魅力穿搭课', '舞台导演课'],
    },
    minutes: [30, 90],
  },
  进修学院: {
    courses: {
      力量: ['领航员特训', '宗师格斗特训'],
      魅力: ['巨星自我修养', '歌剧院首席带演'],
      智力: ['灵犀演说特训', '策略模拟推演'],
    },
    minutes: [45, 135],
  },
}

const text = (value: unknown): string => typeof value === 'string' ? value.trim() : ''
const SUBJECTS = new Set(['力量', '智力', '魅力'])

/** 已识别学园对应的 [短课, 长课] 分钟数；未识别阶段返回 null，避免套用别的学园时长。 */
export function schoolDurationMinutes(stage: unknown): readonly [number, number] | null {
  const key = text(stage)
  const school = Object.prototype.hasOwnProperty.call(SCHOOL_COURSES, key)
    ? SCHOOL_COURSES[key] : undefined
  return school ? school.minutes : null
}

export interface LiveSchoolCourseInfo {
  course?: unknown
  course_attr?: unknown
  course_kind?: unknown
  course_completed?: unknown
}

/** 新版学园同一属性×档位有 2~4 门不同课程：若最近实测课程与当前配置一致则显示真实课名，
 *  否则展示「属性 · 档位」，避免拿旧版单一课程名误导用户。 */
export function liveSchoolCourseLabel(
  prog: LiveSchoolCourseInfo | null | undefined,
  attribute: unknown,
  duration: unknown,
): string {
  const rawAttribute = text(attribute)
  const subject = SUBJECTS.has(rawAttribute) ? rawAttribute : ''
  const rawDuration = text(duration)
  const kind = rawDuration === '短课' || rawDuration === '长课' ? rawDuration : ''
  const liveName = text(prog?.course)
  if (
    liveName &&
    subject &&
    kind &&
    text(prog?.course_attr) === subject &&
    text(prog?.course_kind) === kind
  ) {
    return liveName
  }
  return [subject, kind].filter(Boolean).join(' · ') || '待识别课程'
}

/** 任务按配置选择的课程；duration 必须用配置档位，不能用结算的实际分钟数。 */
export function schoolCourseName(stage: unknown, attribute: unknown, duration: unknown): string {
  const rawAttribute = text(attribute)
  const subject = SUBJECTS.has(rawAttribute) ? rawAttribute : ''
  const rawDuration = text(duration)
  const kind = rawDuration === '短课' || rawDuration === '长课' ? rawDuration : ''
  const school = Object.prototype.hasOwnProperty.call(SCHOOL_COURSES, text(stage))
    ? SCHOOL_COURSES[text(stage)] : undefined

  if (school) {
    const courses = school.courses[subject]
    const name = courses && kind ? courses[kind === '短课' ? 0 : 1] : null
    if (name) return name
  }
  return [subject, kind].filter(Boolean).join(' · ') || '待识别课程'
}
