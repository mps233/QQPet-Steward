import type { Data } from '../api'
import { assetUrl } from '../lib/connection'
import { liveSchoolCourseLabel, schoolDurationMinutes } from '../lib/school-course'
import { Switch } from './form'
import {
  IconBolt,
  IconClock,
  IconTreeNode,
  IconWorkBag,
  OutdoorProgressBar,
  OutdoorShell,
  OutdoorStepper,
  outdoorAsset,
} from './OutdoorShell'

type SubjectTab = '智力' | '力量' | '魅力'

const SUBJECT_TABS: { key: SubjectTab; label: string }[] = [
  { key: '智力', label: '智力' },
  { key: '力量', label: '力量' },
  { key: '魅力', label: '魅力' },
]

const boolOf = (ed: Record<string, unknown>, k: string): boolean => !!ed[k]
const numOf = (ed: Record<string, unknown>, k: string, fb: number): number => {
  const n = typeof ed[k] === 'number' ? (ed[k] as number) : Number(ed[k])
  return Number.isFinite(n) ? n : fb
}
const strOf = (ed: Record<string, unknown>, k: string, fb = ''): string => {
  const v = ed[k]
  return v === null || v === undefined || v === '' ? fb : String(v)
}

function TabIcon({ subject }: { subject: SubjectTab }) {
  if (subject === '智力') {
    return (
      <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <path d="M9 21h6v-1.5H9V21zm3-19a7 7 0 0 0-4 12.74V17a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1v-2.26A7 7 0 0 0 12 2z" />
      </svg>
    )
  }
  if (subject === '力量') {
    return (
      <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <path d="M18.5 8.5c-1.2 0-2.3.5-3 1.4V7a3 3 0 0 0-6 0v2.1c-.4-.1-.8-.1-1.2-.1A3.3 3.3 0 0 0 5 12.3v2.2A6.5 6.5 0 0 0 11.5 21h2A6.5 6.5 0 0 0 20 14.5v-3a3 3 0 0 0-1.5-3z" />
      </svg>
    )
  }
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 2.5a3.2 3.2 0 0 1 2.9 4.5 3.2 3.2 0 0 1 4.1 4.1 3.2 3.2 0 0 1-1.6 5.8 3.2 3.2 0 0 1-5.4 2.1 3.2 3.2 0 0 1-5.4-2.1 3.2 3.2 0 0 1-1.6-5.8A3.2 3.2 0 0 1 9.1 7 3.2 3.2 0 0 1 12 2.5zm0 7a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z" />
    </svg>
  )
}

export function SchoolConfigPage({
  data,
  onSave,
  onBack,
  onOpenWork,
  onOpenPlan,
}: {
  data: Data
  onSave: (u: Record<string, unknown>) => Promise<void>
  onBack: () => void
  onOpenWork: () => void
  onOpenPlan: () => void
}) {
  const ed = data.editable ?? {}
  const td = data.today_duration
  const prog = data.progress?.school
  const stage = prog?.school || ''
  const stageMins = schoolDurationMinutes(stage)
  const learned = prog?.learned ?? 0

  const schoolEnabled = boolOf(ed, 'school_enabled')
  const rawAttr = strOf(ed, 'school_attribute', '智力')
  const duration = strOf(ed, 'school_duration', '短课')
  const strategy = strOf(ed, 'school_strategy', '收益优先')
  const schoolTimes = numOf(ed, 'school_times', 0)
  const studyQuota = numOf(ed, 'study_quota_hours', 5)
  const coinThreshold = numOf(ed, 'coin_threshold', 2000)
  const claimAd = boolOf(ed, 'claim_ad_bonus')
  const itemsEnabled = boolOf(ed, 'items_enabled')
  const itemsStudy = numOf(ed, 'items_study_per_day', 5)
  const hourglassEnabled = boolOf(ed, 'items_hourglass_enabled')
  const hourglassThreshold = numOf(ed, 'items_hourglass_threshold', 80)
  const careerWatch = boolOf(ed, 'career_watch')
  const careerStop = boolOf(ed, 'career_stop_study')
  const careerInterval = numOf(ed, 'career_interval', 30)

  const activeSubject: SubjectTab =
    rawAttr === '力量' || rawAttr === '魅力' ? rawAttr : '智力'

  const courseName = liveSchoolCourseLabel(prog, activeSubject, duration)
  const liveMatched =
    !!prog?.course &&
    prog.course_attr === activeSubject &&
    prog.course_kind === duration
  const learnMin = td?.learn_min ?? 0
  const quotaMin = Math.max(60, studyQuota * 60)
  const effPct = td?.eff_pct ?? 100

  return (
    <OutdoorShell
      variant="school"
      onBack={onBack}
      topRightButtons={[
        { title: '职业树', icon: <IconTreeNode />, onClick: onOpenPlan },
        { title: '切换到打工设置', icon: <IconWorkBag />, onClick: onOpenWork },
      ]}
      headerPlaque={
        <div className="oc-chalk-overlay">
          <div className="oc-chalk-pill-slot">
            <span className="oc-chalk-pill-text">{stage || '宠物学园'}</span>
          </div>
          <div className="oc-chalk-title-slot">
            <h1 className="oc-chalk-title">学习设置</h1>
            <button
              type="button"
              className={'oc-chalk-badge' + (schoolEnabled ? '' : ' off')}
              onClick={() => void onSave({ school_enabled: !schoolEnabled })}
            >
              {schoolEnabled ? '启用中' : '已停用'}
            </button>
          </div>
          <div className="oc-chalk-bar-slot">
            <OutdoorProgressBar
              value={learnMin}
              max={quotaMin}
              label={`今日学习 ${learnMin}/${quotaMin} 分`}
            />
          </div>
        </div>
      }
      folderTabs={
        <div className="oc-folder-tabs" role="tablist" aria-label="学习科目">
          {SUBJECT_TABS.map((t) => {
            const isActive = activeSubject === t.key
            return (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={isActive}
                className={'oc-folder-tab' + (isActive ? ' active' : '')}
                onClick={() => void onSave({ school_attribute: t.key })}
              >
                <TabIcon subject={t.key} />
                <span>{t.label}</span>
              </button>
            )
          })}
        </div>
      }
      sheetContent={
        <div className="oc-paper-flow">
          {/* 1. 课程档位与选课策略 */}
          <div className="oc-sec">
            <div className="oc-sec-head">
              <span className="oc-sec-title">课程档位</span>
              <span className="oc-sec-note">{stage || '按学园自动识别时长'}</span>
            </div>
            <div className="oc-seg-grid cols-2" role="group" aria-label="课程档位">
              <button
                type="button"
                className={'oc-seg-btn' + (duration === '短课' ? ' on' : '')}
                onClick={() => void onSave({ school_duration: '短课' })}
              >
                {stageMins ? `短课 · ${stageMins[0]}分` : '短课'}
              </button>
              <button
                type="button"
                className={'oc-seg-btn' + (duration === '长课' ? ' on' : '')}
                onClick={() => void onSave({ school_duration: '长课' })}
              >
                {stageMins ? `长课 · ${stageMins[1]}分` : '长课'}
              </button>
            </div>
            <div className="oc-sec-head" style={{ marginTop: 10 }}>
              <span className="oc-sec-title">选课策略</span>
              <span className="oc-sec-note">
                {strategy === '结课图鉴优先'
                  ? '先刷满未结课拿证书'
                  : '优先紫边职业专属课'}
              </span>
            </div>
            <div className="oc-seg-grid cols-2" role="group" aria-label="选课策略">
              <button
                type="button"
                className={'oc-seg-btn' + (strategy !== '结课图鉴优先' ? ' on' : '')}
                onClick={() => void onSave({ school_strategy: '收益优先' })}
              >
                收益优先
              </button>
              <button
                type="button"
                className={'oc-seg-btn' + (strategy === '结课图鉴优先' ? ' on' : '')}
                onClick={() => void onSave({ school_strategy: '结课图鉴优先' })}
              >
                结课图鉴优先
              </button>
            </div>
            <div className="oc-field-tip" style={{ paddingTop: 2 }}>
              {strategy === '结课图鉴优先'
                ? '先把同档未结课逐门上满拿结课证书，全结课后再重修高收益课；未解锁隐藏职业自动上普通课。'
                : '同档优先奖励最高的紫边隐藏职业专属课（收益+20%~25%）；未解锁隐藏职业自动按普通课逐门结课。'}
            </div>
          </div>

          {/* 2. 配额与阈值 */}
          <div className="oc-sec">
            <div className="oc-sec-head">
              <span className="oc-sec-title">每日配额与门槛</span>
              <span className="oc-sec-note">点按即时生效</span>
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">今日学习配额</span>
                <span className="oc-field-tip">0 不学，24 近似不限</span>
              </div>
              <OutdoorStepper
                value={studyQuota}
                min={0}
                max={24}
                step={1}
                suffix="h"
                ariaLabel="今日学习配额"
                onCommit={(v) => void onSave({ study_quota_hours: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">每天次数上限</span>
                <span className="oc-field-tip">0 = 不限次数</span>
              </div>
              <OutdoorStepper
                value={schoolTimes}
                min={0}
                max={999}
                step={1}
                ariaLabel="每天学习次数上限"
                onCommit={(v) => void onSave({ school_times: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">金币优先阈值</span>
                <span className="oc-field-tip">≥此值先学，低于先打工</span>
              </div>
              <OutdoorStepper
                value={coinThreshold}
                min={0}
                max={999999}
                step={100}
                ariaLabel="金币优先阈值"
                onCommit={(v) => void onSave({ coin_threshold: v })}
              />
            </div>
          </div>

          {/* 3. 道具与职业监控 */}
          <div className="oc-sec">
            <div className="oc-sec-head">
              <span className="oc-sec-title">道具与职业监控</span>
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">每天学习用道具</span>
                <span className="oc-field-tip">高钙奶/酸奶，-1 = 用完</span>
              </div>
              <OutdoorStepper
                value={itemsStudy}
                min={-1}
                max={99}
                step={1}
                ariaLabel="每天学习用道具数"
                onCommit={(v) => void onSave({ items_study_per_day: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">晨光沙漏保留下限</span>
                <span className="oc-field-tip">超此值自动加速，80 防溢出</span>
              </div>
              <OutdoorStepper
                value={hourglassThreshold}
                min={0}
                max={100}
                step={5}
                ariaLabel="晨光沙漏保留下限"
                onCommit={(v) => void onSave({ items_hourglass_threshold: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">监控隐藏职业解锁</span>
                <span className="oc-field-tip">结课后查职业树并推送</span>
              </div>
              <Switch on={careerWatch} onToggle={() => void onSave({ career_watch: !careerWatch })} />
            </div>
            {careerWatch && (
              <>
                <div className="oc-field-row oc-field-row--sub">
                  <span className="oc-field-label">解锁后自动停学</span>
                  <Switch
                    on={careerStop}
                    onToggle={() => void onSave({ career_stop_study: !careerStop })}
                  />
                </div>
                <div className="oc-field-row oc-field-row--sub">
                  <span className="oc-field-label">兜底检查间隔</span>
                  <OutdoorStepper
                    value={careerInterval}
                    min={5}
                    max={1440}
                    step={5}
                    suffix="分"
                    ariaLabel="隐藏职业检查间隔"
                    onCommit={(v) => void onSave({ career_interval: v })}
                  />
                </div>
              </>
            )}
          </div>
        </div>
      }
      /* 底部固定短卡片（1:1 保持官方高度与内部排版，绝不扩展） */
      petAvatarUrl={data.pet_avatar}
      detailTitle={courseName}
      detailSub={
        liveMatched && prog?.course_completed
          ? `今日 ${learned} 次 · 进阶重修`
          : `今日 ${learned} 次`
      }
      detailMeta={
        <>
          <span className="oc-meta-item">
            <IconClock />
            {stageMins ? `${duration === '长课' ? stageMins[1] : stageMins[0]}分钟` : duration}
          </span>
          <span className="oc-meta-item">
            <img src={assetUrl('/qp-icons/official/cap_coin.png')} alt="" />
            ≥{coinThreshold}
          </span>
          <span className="oc-meta-item">
            <IconBolt />
            配额{studyQuota}h
          </span>
        </>
      }
      trayStatusText={effPct < 100 ? '疲劳' : schoolEnabled ? '效率' : '停用'}
      trayStatusWarn={effPct < 100 || !schoolEnabled}
      trayTiles={[
        {
          title: '学习/打工道具开关',
          tone: 'peach',
          iconSrc: outdoorAsset('/qp-icons/official/milk_high_cal.png'),
          value: itemsEnabled ? (itemsStudy < 0 ? '全用' : `+${itemsStudy}`) : '关',
          active: itemsEnabled,
          onClick: () => void onSave({ items_enabled: !itemsEnabled }),
        },
        {
          title: '结算看广告领高钙奶',
          tone: 'lavender',
          iconSrc: outdoorAsset('/qp-icons/official/americano.png'),
          value: claimAd ? '广告' : '关',
          active: claimAd,
          onClick: () => void onSave({ claim_ad_bonus: !claimAd }),
        },
        {
          title: '晨光沙漏自动加速',
          tone: 'sky',
          iconSrc: outdoorAsset('/qp-icons/official/morning_hourglass.png'),
          value: hourglassEnabled ? `${hourglassThreshold}` : '关',
          active: hourglassEnabled,
          onClick: () => void onSave({ items_hourglass_enabled: !hourglassEnabled }),
        },
      ]}
      ctaLabel={schoolEnabled ? '学习已开' : '开启学习'}
      ctaOff={!schoolEnabled}
      onCtaClick={() => void onSave({ school_enabled: !schoolEnabled })}
    />
  )
}
