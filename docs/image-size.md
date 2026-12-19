# Full Linux image size

The x64 images were measured locally with Media SDK 3.2.0 and InsMetaDataSDK 2.0.2. GB and MB below use decimal units. The gzip column sums separately compressed Docker layer tar streams at level 6 and estimates a first pull.

| Artifact | Uncompressed | Compressed |
| --- | ---: | ---: |
| Original Linux full image | 5.502 GB | 2.266 GB |
| Revised Linux full image | 5.497 GB | 2.278 GB |
| Slim Linux controller | 714 MB | 251 MB |
| Windows worker ZIP | 2.744 GB (2.56 GiB) | 1.111 GB |

The original Linux SDK layer accounted for 4.753 GB, including the bridge. The Windows worker ZIP contains 2.402 GB of SDK files, 300 MB of media tools and 23 MB of Python. The Linux image also includes an Ubuntu userspace, media tools and GPU-related system libraries.

| Largest individual Linux SDK files | Size |
| --- | ---: |
| OpenCV world 4.7 | 2,224 MB |
| cuDNN CNN inference | 571 MB |
| cuBLASLt | 333 MB |
| cuSPARSE | 240 MB |
| cuSOLVER | 235 MB |
| Media SDK | 163 MB |
| cuBLAS | 151 MB |
| cuFFT | 137 MB |
| cuDNN advanced inference | 125 MB |

The Media SDK has a direct ELF dependency on the monolithic OpenCV library. Its CUDA fatbinary section accounts for 1.922 GB of that file. Windows ships 66 separate OpenCV DLLs totaling 1.305 GB and a 441 MB TensorRT DLL. Linux uses a different library set, including cuDNN. The Linux runtime inventory found no byte-identical regular shared libraries. The multiple names for a single versioned library are filesystem links.

Static dependency inspection misses libraries loaded at runtime. In particular, the vendor cuDNN loader names its inference components even though they are outside the bridge's static dependency closure. The image retains the vendor compute libraries and models for the SDK's GPU and setting selection. The system media tools also need their own library dependencies. For example, FFmpeg resolves the Ubuntu OpenBLAS library while the bridge has a separate SDK library search path.

The full image now excludes the 23.35 MB camera-control library and includes the 18.07 MB of models copied from the package's `bin/models`. The old source directory contained no model files. The net reduction measured by Docker was 5.27 MB, while the initial compressed pull increased by 11.63 MB. The SDK layer is independent of the bridge and application layers. A local rebuild with a different native bridge reused the 4.75 GB SDK layer from the build cache. Distribution builds must produce the same SDK layer digest to reuse it across pulls.

To check a local build, inspect the image and the SDK directory.

```sh
docker image inspect --format '{{.Size}}' 360-export-server:full
docker history 360-export-server:full
docker run --rm --entrypoint sh 360-export-server:full \
  -c 'du -ab /opt/360-export-server/sdk | sort -nr | head -40'
```

For compressed estimates, `docker save` both images and gzip each referenced layer tar separately. Compare the sum of those sizes for each image. The ZIP central directory provides the equivalent packed and unpacked Windows file inventory.
