# Third-party components

The MIT license in this repository covers 360-export-server's own code. Bundled components retain their own licenses and notices.

- The full Linux image and both Windows ZIPs include the Insta360 Media SDK and InsMetaDataSDK runtime and models as part of the application. Copyright Arashi Vision Inc. and its licensors. [Insta360 SDK license](https://www.insta360.com/support/supportcourse?post_id=20734)
- The application launches FFmpeg and FFprobe as separate programs for inspection and validation. Their license depends on the binary's build options. Linux images retain the package copyright information under `/usr/share/doc`. The Windows build inputs supply the corresponding license and source information. [FFmpeg license information](https://ffmpeg.org/legal.html)
- ExifTool runs as a separate program. Linux images retain the package notices under `/usr/share/doc`. The Windows build inputs supply the ExifTool distribution and its notices. [ExifTool license](https://exiftool.org/#license)
- Python and its dependencies retain their respective licenses. Both Windows ZIPs include Python's embeddable distribution, and installed Python libraries retain their distribution metadata.
