"""
Automobilista 2 shared memory layout ("$pcars2$", SharedMemory.h version 14).

Field order and types follow SharedMemory.h shipped with AMS2
(Support\\SharedMemory\\AMS2_SharedMemoryExampleApp), natural C alignment.
"""

from __future__ import annotations

import ctypes

AMS2_SHARED_MEMORY_FILE = "$pcars2$"

STRING_LENGTH_MAX = 64
STORED_PARTICIPANTS_MAX = 64
TYRE_COMPOUND_NAME_LENGTH_MAX = 40
TYRE_MAX = 4
VEC_MAX = 3

# mGameState
GAME_EXITED = 0
GAME_FRONT_END = 1
GAME_INGAME_PLAYING = 2
GAME_INGAME_PAUSED = 3
GAME_INGAME_INMENU_TIME_TICKING = 4
GAME_INGAME_RESTARTING = 5
GAME_INGAME_REPLAY = 6
GAME_FRONT_END_REPLAY = 7

# mSessionState
SESSION_NAMES = {
    1: "연습",
    2: "테스트",
    3: "예선",
    4: "포메이션 랩",
    5: "레이스",
    6: "타임 어택",
}

f = ctypes.c_float
u = ctypes.c_uint
i = ctypes.c_int
b = ctypes.c_bool
s64 = ctypes.c_char * STRING_LENGTH_MAX
P = STORED_PARTICIPANTS_MAX


class ParticipantInfo(ctypes.Structure):
    _fields_ = [
        ("mIsActive", b),
        ("mName", s64),
        ("mWorldPosition", f * VEC_MAX),
        ("mCurrentLapDistance", f),
        ("mRacePosition", u),
        ("mLapsCompleted", u),
        ("mCurrentLap", u),
        ("mCurrentSector", i),
    ]


class AMS2SharedMemory(ctypes.Structure):
    _fields_ = [
        ("mVersion", u),
        ("mBuildVersionNumber", u),
        ("mGameState", u),
        ("mSessionState", u),
        ("mRaceState", u),
        ("mViewedParticipantIndex", i),
        ("mNumParticipants", i),
        ("mParticipantInfo", ParticipantInfo * P),
        ("mUnfilteredThrottle", f),
        ("mUnfilteredBrake", f),
        ("mUnfilteredSteering", f),
        ("mUnfilteredClutch", f),
        ("mCarName", s64),
        ("mCarClassName", s64),
        ("mLapsInEvent", u),
        ("mTrackLocation", s64),
        ("mTrackVariation", s64),
        ("mTrackLength", f),
        ("mNumSectors", i),
        ("mLapInvalidated", b),
        ("mBestLapTime", f),
        ("mLastLapTime", f),
        ("mCurrentTime", f),
        ("mSplitTimeAhead", f),
        ("mSplitTimeBehind", f),
        ("mSplitTime", f),
        ("mEventTimeRemaining", f),
        ("mPersonalFastestLapTime", f),
        ("mWorldFastestLapTime", f),
        ("mCurrentSector1Time", f),
        ("mCurrentSector2Time", f),
        ("mCurrentSector3Time", f),
        ("mFastestSector1Time", f),
        ("mFastestSector2Time", f),
        ("mFastestSector3Time", f),
        ("mPersonalFastestSector1Time", f),
        ("mPersonalFastestSector2Time", f),
        ("mPersonalFastestSector3Time", f),
        ("mWorldFastestSector1Time", f),
        ("mWorldFastestSector2Time", f),
        ("mWorldFastestSector3Time", f),
        ("mHighestFlagColour", u),
        ("mHighestFlagReason", u),
        ("mPitMode", u),
        ("mPitSchedule", u),
        ("mCarFlags", u),
        ("mOilTempCelsius", f),
        ("mOilPressureKPa", f),
        ("mWaterTempCelsius", f),
        ("mWaterPressureKPa", f),
        ("mFuelPressureKPa", f),
        ("mFuelLevel", f),
        ("mFuelCapacity", f),
        ("mSpeed", f),
        ("mRpm", f),
        ("mMaxRPM", f),
        ("mBrake", f),
        ("mThrottle", f),
        ("mClutch", f),
        ("mSteering", f),
        ("mGear", i),
        ("mNumGears", i),
        ("mOdometerKM", f),
        ("mAntiLockActive", b),
        ("mLastOpponentCollisionIndex", i),
        ("mLastOpponentCollisionMagnitude", f),
        ("mBoostActive", b),
        ("mBoostAmount", f),
        ("mOrientation", f * VEC_MAX),
        ("mLocalVelocity", f * VEC_MAX),
        ("mWorldVelocity", f * VEC_MAX),
        ("mAngularVelocity", f * VEC_MAX),
        ("mLocalAcceleration", f * VEC_MAX),
        ("mWorldAcceleration", f * VEC_MAX),
        ("mExtentsCentre", f * VEC_MAX),
        ("mTyreFlags", u * TYRE_MAX),
        ("mTerrain", u * TYRE_MAX),
        ("mTyreY", f * TYRE_MAX),
        ("mTyreRPS", f * TYRE_MAX),
        ("mTyreSlipSpeed", f * TYRE_MAX),
        ("mTyreTemp", f * TYRE_MAX),
        ("mTyreGrip", f * TYRE_MAX),
        ("mTyreHeightAboveGround", f * TYRE_MAX),
        ("mTyreLateralStiffness", f * TYRE_MAX),
        ("mTyreWear", f * TYRE_MAX),
        ("mBrakeDamage", f * TYRE_MAX),
        ("mSuspensionDamage", f * TYRE_MAX),
        ("mBrakeTempCelsius", f * TYRE_MAX),
        ("mTyreTreadTemp", f * TYRE_MAX),
        ("mTyreLayerTemp", f * TYRE_MAX),
        ("mTyreCarcassTemp", f * TYRE_MAX),
        ("mTyreRimTemp", f * TYRE_MAX),
        ("mTyreInternalAirTemp", f * TYRE_MAX),
        ("mCrashState", u),
        ("mAeroDamage", f),
        ("mEngineDamage", f),
        ("mAmbientTemperature", f),
        ("mTrackTemperature", f),
        ("mRainDensity", f),
        ("mWindSpeed", f),
        ("mWindDirectionX", f),
        ("mWindDirectionY", f),
        ("mCloudBrightness", f),
        ("mSequenceNumber", u),
        ("mWheelLocalPositionY", f * TYRE_MAX),
        ("mSuspensionTravel", f * TYRE_MAX),
        ("mSuspensionVelocity", f * TYRE_MAX),
        ("mAirPressure", f * TYRE_MAX),
        ("mEngineSpeed", f),
        ("mEngineTorque", f),
        ("mWings", f * 2),
        ("mHandBrake", f),
        ("mCurrentSector1Times", f * P),
        ("mCurrentSector2Times", f * P),
        ("mCurrentSector3Times", f * P),
        ("mFastestSector1Times", f * P),
        ("mFastestSector2Times", f * P),
        ("mFastestSector3Times", f * P),
        ("mFastestLapTimes", f * P),
        ("mLastLapTimes", f * P),
        ("mLapsInvalidated", b * P),
        ("mRaceStates", u * P),
        ("mPitModes", u * P),
        ("mOrientations", (f * VEC_MAX) * P),
        ("mSpeeds", f * P),
        ("mCarNames", s64 * P),
        ("mCarClassNames", s64 * P),
        ("mEnforcedPitStopLap", i),
        ("mTranslatedTrackLocation", s64),
        ("mTranslatedTrackVariation", s64),
        ("mBrakeBias", f),
        ("mTurboBoostPressure", f),
        ("mTyreCompound", (ctypes.c_char * TYRE_COMPOUND_NAME_LENGTH_MAX) * TYRE_MAX),
        ("mPitSchedules", u * P),
        ("mHighestFlagColours", u * P),
        ("mHighestFlagReasons", u * P),
        ("mNationalities", u * P),
        ("mSnowDensity", f),
        ("mSessionDuration", f),
        ("mSessionAdditionalLaps", i),
        ("mTyreTempLeft", f * TYRE_MAX),
        ("mTyreTempCenter", f * TYRE_MAX),
        ("mTyreTempRight", f * TYRE_MAX),
        ("mDrsState", u),
        ("mRideHeight", f * TYRE_MAX),
        ("mJoyPad0", u),
        ("mDPad", u),
        ("mAntiLockSetting", i),
        ("mTractionControlSetting", i),
        ("mErsDeploymentMode", i),
        ("mErsAutoModeEnabled", b),
        ("mClutchTemp", f),
        ("mClutchWear", f),
        ("mClutchOverheated", b),
        ("mClutchSlipping", b),
        ("mYellowFlagState", i),
        ("mSessionIsPrivate", b),
        ("mLaunchStage", i),
    ]


ERS_MODES = {
    0: "",
    1: "OFF",
    2: "BUILD",
    3: "BALANCED",
    4: "ATTACK",
    5: "QUAL",
}
