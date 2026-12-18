"""Constants components of Signal Export Beautifier."""
from __future__ import annotations






APP_NAME = "Signal Export Beautifier"
KNOWN_TOP_LEVEL = {
    "version",
    "account",
    "recipient",
    "stickerPack",
    "chat",
    "chatFolder",
    "chatItem",
    "notificationProfile",
}

SENSITIVE_FIELDS = {
    "profileKey",
    "identityKey",
    "masterKey",
    "packKey",
    "mediaRootBackupKey",
    "svrPin",
    "entropy",
    "key",
    "localKey",
}

SENSITIVE_PATH_HINTS = {
    "usernameLink.entropy",
    "locatorInfo.key",
    "locatorInfo.localKey",
}

TEXT_KEYS = {
    "text",
    "body",
    "message",
    "messageText",
    "displayText",
    "caption",
    "description",
    "note",
    "title",
}

TIMESTAMP_KEYS = [


    "dateSent",
    "dateSentMs",
    "sentAt",
    "sentAtMs",
    "timestamp",
    "timestampMs",
    "serverTimestamp",
    "dateServerSent",
    "dateServerSentMs",
    "receivedAt",
    "receivedAtMs",
    "dateReceived",
    "dateReceivedMs",
    "createdAt",
    "date",
]

DIRECT_PATH_KEYS = {
    "path",
    "localPath",
    "filePath",
    "absolutePath",
    "relativePath",
    "backupPath",
    "exportPath",
}

HASH_KEYS = {
    "plaintextHash",
    "sha256",
    "digest",
    "hash",
    "fileHash",
    "contentHash",
}

MIME_KEYS = {"contentType", "mimeType", "mime", "type"}
SIZE_KEYS = {"size", "sizeBytes", "byteLength", "length"}
FILENAME_KEYS = {"fileName", "filename", "name", "displayName"}

EXPORT_SETTING_KEYS = {
    "version",
    "backupTimeMs",
    "currentAppVersion",
    "bubbleColorPreset",
    "appTheme",
    "linkPreviews",
    "preferContactAvatars",
    "keepMutedChatsArchived",
    "defaultSentMediaQuality",
    "universalExpireTimerSeconds",
    "universalExpireTimer",
    "displayBadgesOnProfile",
    "hasSetMyStoriesPrivacy",
    "storiesDisabled",
    "phoneNumberSharingMode",
    "phoneNumberDiscoverability",
    "notDiscoverableByPhoneNumber",
    "storyViewReceiptsEnabled",
}

OWNER_ABOUT_KEYS = {
    "about",
    "profileAbout",
    "profileAboutText",
    "aboutText",
    "status",
    "bio",
}



MEDIA_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}
MEDIA_VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
MEDIA_AUDIO_EXT = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac", ".weba"}



PROJECT_REPO = "Tormented/signal-export-beautifier"
PROJECT_RELEASE = "v1.0.0"
