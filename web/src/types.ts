export const vehicleClasses = ['car', 'truck', 'bus', 'motorcycle'] as const

export type VehicleClass = (typeof vehicleClasses)[number]

/** Crossing direction in screen space; x increases right and y increases down. */
export type Direction = 'down' | 'up' | 'right' | 'left'

export type LineOrientation = 'horizontal' | 'vertical'

/** Inference hardware preference: auto = TensorRT/CUDA/DirectML if present, else CPU. */
export type DevicePreference = 'auto' | 'gpu' | 'cpu'

/**
 * Detection confidence: `max` = best single vehicle class; `combined` = chance
 * that the box is any vehicle, so a van split between car and truck is kept.
 */
export type VehicleScoreMode = 'max' | 'combined'

/** Versioned detector-input transform; profile ids are persisted in session exports. */
export type PreprocessingProfileId = 'standard-v1' | 'night-clahe-v1'

/** Axis-aligned rectangle, all values normalized to [0, 1] frame space. */
export interface RectNorm {
  left: number
  top: number
  width: number
  height: number
}

export interface PointNorm {
  x: number
  y: number
}

/**
 * A counting zone: vehicles are counted exactly once when a confirmed
 * track crosses the zone's line while inside the line's bounded extent.
 */
export interface CountingZone {
  id: string
  label: string
  region: RectNorm
  lineOrientation: LineOrientation
  /**
   * Position of the line on its perpendicular axis: top-to-bottom for a
   * horizontal line, left-to-right for a vertical line.
   */
  lineOffset: number
}

/** A single-frame detector output, normalized to full-frame space. */
export interface Detection {
  vehicleClass: VehicleClass
  confidence: number
  box: RectNorm
}

/** Immutable per-frame view of a live track, for overlay rendering. */
export interface TrackSnapshot {
  id: number
  vehicleClass: VehicleClass
  confidence: number
  box: RectNorm
  /** Number of matched detections over the track lifetime. */
  hits: number
  /** True once the track has enough hits to be eligible for counting. */
  confirmed: boolean
  /** True when this frame's position is predicted (no detection matched). */
  coasting: boolean
  /** Recent real observation centers, oldest first. */
  trail: PointNorm[]
  /** Zone ids this track has already been counted in. */
  countedZones: string[]
}

/** One vehicle counted crossing one zone's line. */
export interface CountEvent {
  /** Monotonic sequence number within a session. */
  seq: number
  trackId: number
  zoneId: string
  vehicleClass: VehicleClass
  direction: Direction
  /** Video timestamp of the crossing, in seconds. */
  videoTime: number
  /** Truck share of the track's car+truck evidence (0 car .. 1 truck); null for bus/motorcycle. */
  truckShare?: number | null
  /** The model could not tell car from truck: a review hint, not a vehicle category. */
  uncertainCarTruck?: boolean
  /** File name of the saved evidence crop, if crops were requested. */
  crop?: string | null
}

/** Mirrors `AnalysisConfig` in engine/aivision/schema.py (camelCase JSON). */
export interface AnalysisConfig {
  /** Detector model id, e.g. `rfdetr-small` (see GET /api/info). */
  modelId: string
  device: DevicePreference
  /** Recorded in exports; the Python engine currently applies no pixel transform. */
  preprocessingProfileId: PreprocessingProfileId
  /** Minimum detection confidence for starting a track, 0..1. */
  confidence: number
  vehicleScore: VehicleScoreMode
  /** Save a crop of every uncertain car/truck count on this machine. */
  saveUncertainCrops: boolean
  /** Analysed frames per second of video time; 0 analyses every frame. */
  samplingFps: number
  zones: CountingZone[]
}

/** What the backend actually used for a run. */
export interface EngineInfo {
  modelId: string
  /** TensorRT, CUDA, DirectML or CPU. */
  provider: string
  precision: string
  inputSize: number
  /** Providers that failed before this one was chosen, if any. */
  fallbacks?: string
}

export interface DirectionCounts {
  down: number
  up: number
  right: number
  left: number
}

export interface ZoneCounts {
  zoneId: string
  label: string
  lineOrientation: LineOrientation
  total: number
  byDirection: DirectionCounts
  byClass: Record<VehicleClass, number>
}

export interface SessionCounts {
  total: number
  byClass: Record<VehicleClass, number>
  byDirection: DirectionCounts
  /** Car/truck counts flagged uncertain; already included in byClass. */
  uncertainCarTruck: number
  zones: ZoneCounts[]
}

export interface FlowBucket {
  byDirection: DirectionCounts
  /** Bucket start, video seconds. */
  start: number
  /** Bucket length, seconds. */
  length: number
  count: number
}
