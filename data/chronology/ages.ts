/**
 * Canonical historical ages taxonomy for Open Library (`CC0-1.0`).
 *
 * Covers the Scripture anchor (`scripture`), the six post-crucifixion Church History ages
 * (`pre-nicaea`, `post-nicaea`, `dark-ages`, `reformation`, `awakenings`, `pentecostal`),
 * the parallel Anabaptist track (`anabaptist`), and key historical milestones.
 *
 * Ranges are half-open `[start, end)` in whole AD years (traditional chronology: Crucifixion = AD 33).
 */

export type AgeId =
  | "scripture"
  | "pre-nicaea"
  | "post-nicaea"
  | "dark-ages"
  | "reformation"
  | "awakenings"
  | "pentecostal";

export type TrackId = "anabaptist";

export type TaxonomyId = AgeId | TrackId;

export interface Age {
  readonly id: AgeId;
  readonly ordinal: number;
  readonly name: string;
  readonly short: string;
  readonly start: number | null;
  readonly end: number | null;
  readonly startPlaceholder: boolean;
  readonly endPlaceholder: boolean;
  readonly startUncertain?: boolean;
  readonly boundaryNote?: string;
  readonly colorToken: string;
}

export interface Track {
  readonly id: TrackId;
  readonly name: string;
  readonly parent: AgeId;
  readonly start: number;
  readonly end: number | null;
  readonly startPlaceholder: boolean;
  readonly endPlaceholder: boolean;
  readonly colorToken: string;
}

export interface Milestone {
  readonly id: string;
  readonly name: string;
  readonly year?: number;
  readonly from?: string;
  readonly to?: string;
  readonly boundary?: { readonly after: AgeId; readonly before: AgeId };
  readonly within?: AgeId;
  readonly note?: string;
  readonly copy?: string;
}

export const SCRIPTURE_AGE: Age = {
  id: "scripture",
  ordinal: 0,
  name: "Scripture",
  short: "Scripture",
  start: null,
  end: 100,
  startPlaceholder: false,
  endPlaceholder: false,
  colorToken: "--age-scripture",
};

export const AGES: readonly Age[] = [
  SCRIPTURE_AGE,
  {
    id: "pre-nicaea",
    ordinal: 1,
    name: "Pre-Nicaea",
    short: "Pre-Nicaea",
    start: 33,
    end: 325,
    startPlaceholder: false,
    endPlaceholder: false,
    colorToken: "--age-pre-nicaea",
  },
  {
    id: "post-nicaea",
    ordinal: 2,
    name: "The Doctors",
    short: "The Doctors",
    start: 325,
    end: 681,
    startPlaceholder: false,
    endPlaceholder: false,
    colorToken: "--age-post-nicaea",
  },
  {
    id: "dark-ages",
    ordinal: 3,
    name: "The Dark Ages",
    short: "Dark Ages",
    start: 681,
    end: 1453,
    startPlaceholder: false,
    endPlaceholder: false,
    colorToken: "--age-dark-ages",
  },
  {
    id: "reformation",
    ordinal: 4,
    name: "The Reformation",
    short: "Reformation",
    start: 1453,
    end: 1730,
    startPlaceholder: false,
    endPlaceholder: true,
    colorToken: "--age-reformation",
  },
  {
    id: "awakenings",
    ordinal: 5,
    name: "The Awakenings",
    short: "Awakenings",
    start: 1730,
    end: 1867,
    startPlaceholder: true,
    endPlaceholder: false,
    startUncertain: true,
    boundaryNote: "Where the Enlightenment begins is uncertain; something else runs alongside it.",
    colorToken: "--age-awakenings",
  },
  {
    id: "pentecostal",
    ordinal: 6,
    name: "The Pentecostal Age",
    short: "Pentecostal Age",
    start: 1867,
    end: null,
    startPlaceholder: false,
    endPlaceholder: false,
    colorToken: "--age-pentecostal",
  },
];

export const TRACKS: readonly Track[] = [
  {
    id: "anabaptist",
    name: "The Anabaptists",
    parent: "reformation",
    start: 1525,
    end: 1730,
    startPlaceholder: false,
    endPlaceholder: true,
    colorToken: "--track-anabaptist",
  },
];

export const MILESTONES: readonly Milestone[] = [
  {
    id: "third-council-of-constantinople",
    name: "The Third Council of Constantinople",
    from: "680-11",
    to: "681-09",
    year: 681,
    boundary: { after: "post-nicaea", before: "dark-ages" },
    copy: "The Third Council of Constantinople (680–681) condemned Monothelitism and posthumously anathematized Pope Honorius I: the point where the tension starts.",
  },
  {
    id: "fall-of-constantinople",
    name: "The fall of Constantinople",
    from: "1453-05-29",
    year: 1453,
    boundary: { after: "dark-ages", before: "reformation" },
    copy: "With the fall of Constantinople, Greek manuscripts and scholars moved west. Readers went back to the Greek: the Greek Old Testament and the Greek New Testament. That began the momentum of translation that fed the Reformation.",
  },
  {
    id: "vineland-camp-meeting",
    name: "The Vineland, New Jersey holiness camp meeting",
    from: "1867-07",
    year: 1867,
    boundary: { after: "awakenings", before: "pentecostal" },
  },
  {
    id: "holiness-and-healing-revivalists",
    name: "The holiness movement and healing revivalists (e.g. John Alexander Dowie)",
    within: "pentecostal",
  },
  {
    id: "bethel-bible-school-topeka",
    name: "Parham's Bethel Bible School, Topeka",
    from: "1901-01-01",
    year: 1901,
    within: "pentecostal",
    note: "Agnes Ozman spoke in tongues, Jan 1, 1901",
  },
  {
    id: "azusa-street",
    name: "Azusa Street",
    year: 1906,
    within: "pentecostal",
  },
];

/** Return the post-crucifixion age containing whole AD `year`, or `null` if before AD 33. */
export function ageOfYear(year: number): Age | null {
  for (const age of AGES) {
    if (age.id === "scripture" || age.start === null) continue;
    if (year >= age.start && (age.end === null || year < age.end)) {
      return age;
    }
  }
  return null;
}
