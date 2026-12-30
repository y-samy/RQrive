import QtQuick

AppIcon {
    id: root
    property string mimeType: ""
    property bool isFolder: false
    readonly property string iconName: {
        var mime = String(mimeType || "").toLowerCase()
        if (isFolder || mime === "application/vnd.google-apps.folder") return "folder"
        if (mime === "application/vnd.google-apps.document") return "file-word"
        if (mime === "application/vnd.google-apps.spreadsheet") return "file-spreadsheet"
        if (mime === "application/vnd.google-apps.presentation") return "file-presentation"
        if (mime === "application/pdf") return "file-pdf"
        if (mime.indexOf("image/") === 0) return "file-image"
        if (mime.indexOf("audio/") === 0) return "file-audio"
        if (mime.indexOf("video/") === 0) return "file-video"
        if (mime.indexOf("zip") >= 0 || mime.indexOf("compressed") >= 0
                || mime.indexOf("archive") >= 0 || mime.indexOf("tar") >= 0)
            return "file-archive"
        if (mime.indexOf("spreadsheet") >= 0 || mime.indexOf("excel") >= 0
                || mime.indexOf("opendocument.spreadsheet") >= 0)
            return "file-spreadsheet"
        if (mime.indexOf("presentation") >= 0 || mime.indexOf("powerpoint") >= 0
                || mime.indexOf("opendocument.presentation") >= 0)
            return "file-presentation"
        if (mime.indexOf("word") >= 0 || mime.indexOf("opendocument.text") >= 0
                || mime === "application/rtf")
            return "file-word"
        if (mime.indexOf("text/") === 0 || mime.indexOf("json") >= 0
                || mime.indexOf("xml") >= 0 || mime.indexOf("javascript") >= 0)
            return "file-text"
        return "file"
    }
    name: iconName

    // Prefer the active desktop icon theme for registered MIME types. Keep the
    // bundled semantic icon as a portable fallback (notably on Windows setups
    // without a freedesktop icon theme).
    Image {
        anchors.centerIn: parent
        width: root.size
        height: root.size
        readonly property string lookupMime: root.isFolder
                                             || root.mimeType === "application/vnd.google-apps.folder"
                                             ? "inode/directory" : root.mimeType
        visible: lookupMime !== "" && MimeIcons.hasIcon(lookupMime)
                 && status === Image.Ready
        source: lookupMime !== "" && MimeIcons.hasIcon(lookupMime)
                ? "image://mime-icons/" + lookupMime : ""
        fillMode: Image.PreserveAspectFit
        smooth: true
    }
}
