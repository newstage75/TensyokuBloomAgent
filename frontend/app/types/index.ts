export type ChatRole = "user" | "assistant";

export type ChatMessage = {
  id: number;
  role: ChatRole;
  content: string;
  liked?: boolean;
  serverIdx?: number;
};

export type ChatMode = "discover" | "vision" | "sparring";

export type SparringNote = {
  id: string;
  title: string;
  summary: string;
  body: string;
  related_questions: string[];
  source_pair_count?: number;
  generated_at: string;
};

export type ValueItem = {
  label: string;
  description: string;
  confidence: "high" | "medium" | "low";
  starred?: boolean;
};

export type VisionSummary = {
  shortTerm: string;
  midTerm: string;
  longTerm: string;
  shortTermLabel?: string;
  midTermLabel?: string;
  longTermLabel?: string;
};

export type ListItem = {
  id: string;
  text: string;
  starred?: boolean;
};

export type UserInsights = {
  values: ValueItem[];
  vision: VisionSummary;
  strengths: string[];
  themes: string[];
  bucketList: ListItem[];
  neverList: ListItem[];
};

export type JourneyStep = {
  label: string;
  description: string;
  completed: boolean;
};

export type ValueChangeCategory = "discovered" | "strengthened" | "shifted" | "vision_updated" | "removed";

export type ValueChangeEntry = {
  id: string;
  date: string;
  category: ValueChangeCategory;
  title: string;
  description: string;
  source: ChatMode | null;
};

export type SkillResponse = {
  id: string;
  name: string;
  level: string;
  created_at: string;
};

export type RoadmapStep = {
  title: string;
  description: string;
  duration: string;
};

export type MissingSkill = {
  name: string;
  reason: string;
  priority: "high" | "medium" | "low";
};

export type TrainingAction = {
  title: string;
  how: string;
  frequency: string;
};

export type YoutubeSuggestion = {
  title: string;
  url: string;
  why: string;
};

export type Roadmap = {
  id: string;
  goal_id?: string;
  goal_text: string;
  goal_summary?: string;
  roadmap?: {
    short_term: RoadmapStep[];
    mid_term: RoadmapStep[];
    long_term: RoadmapStep[];
  };
  missing_skills?: MissingSkill[];
  training_actions?: TrainingAction[];
  youtube_suggestions?: YoutubeSuggestion[];
  generated_at: string;
};

export type PlanSchedulePhase = {
  phase: string;
  period: string;
  milestones: string[];
};

export type PlanCost = {
  item: string;
  amount: string;
  note?: string;
  timing?: string;
};

export type PlanTip = {
  title: string;
  detail: string;
};

export type PlanSource = {
  title: string;
  url: string;
};

export type LifePlan = {
  id: string;
  plan_id?: string;
  plan_text: string;
  plan_summary?: string;
  schedule?: PlanSchedulePhase[];
  costs?: PlanCost[];
  total_cost?: string;
  tips?: PlanTip[];
  sources?: PlanSource[];
  generated_at: string;
};

export type SavingsMilestone = {
  label: string;
  target: string;
  note?: string;
};

export type SavingsTip = {
  title: string;
  detail: string;
  estimated_effect?: string;
};

export type SavingsPlan = {
  id: string;
  savings_id?: string;
  target_amount: string;
  summary?: string;
  monthly_required?: string;
  duration?: string;
  milestones?: SavingsMilestone[];
  saving_tips?: SavingsTip[];
  sources?: PlanSource[];
  input?: {
    target_amount?: string;
    monthly_saving?: string;
    target_period?: string;
    context?: string;
  };
  generated_at: string;
};

export type PlanReviewAdjustment = {
  area: string;
  suggestion: string;
  reason: string;
};

export type PlanReviewNextAction = {
  action: string;
  why: string;
};

export type PlanReview = {
  status: string;
  progress_summary?: string;
  assessment: string;
  adjustments?: PlanReviewAdjustment[];
  next_actions?: PlanReviewNextAction[];
  encouragement?: string;
};

export type PlanTask = {
  id: string;
  text: string;
  phase?: string | null;
  period?: string | null;
  plan_id?: string | null;
  plan_summary?: string | null;
  done: boolean;
  done_at?: string | null;
  created_at?: string;
};

export type JourneyProgress = {
  discover_completed: boolean;
  vision_completed: boolean;
  insights_generated: boolean;
};

export type RecentRoadmap = {
  id: string;
  goal_text: string;
  goal_summary: string;
  generated_at: string;
};

export type DashboardData = {
  skills_count: number;
  roadmaps_count: number;
  chat_sessions_count: number;
  sparring_notes_count: number;
  journey: JourneyProgress;
  recent_skills: SkillResponse[];
  recent_roadmaps: RecentRoadmap[];
};
