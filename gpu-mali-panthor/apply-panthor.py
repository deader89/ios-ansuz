#!/usr/bin/env python3
"""Patch open-mapple/mapple_gpu_mali for Mali-G615 MC2 (Panthor CSF) on ios-ansuz."""
import os
import sys

ROOT = os.path.abspath(sys.argv[1])


def patch_file(rel, old, new):
    p = os.path.join(ROOT, rel)
    s = open(p, "r").read()
    if new in s:
        print(f"already patched: {rel}")
        return
    assert old in s, f"pattern not found in {rel}:\n{old}"
    open(p, "w").write(s.replace(old, new, 1))
    print(f"patched: {rel}")


# 1. vgpu/vgpu.h: expose vgpu_raw_ioctl() for Panthor CSF selectors
patch_file(
    "vgpu/vgpu.h",
    "int vgpu_ioctl(int fd, enum vgpu_selector sel, void *arg);",
    "int vgpu_ioctl(int fd, enum vgpu_selector sel, void *arg);\n"
    "int vgpu_raw_ioctl(int fd, uint32_t sel, void *arg, size_t size);",
)

# 2. vgpu/vgpu.c: implement vgpu_raw_ioctl()
patch_file(
    "vgpu/vgpu.c",
    "void *vgpu_mmap(int fd, uint64_t token, size_t size)",
    "int vgpu_raw_ioctl(int fd, uint32_t sel, void *arg, size_t size)\n"
    "{\n"
    "    void *conn = lookup(fd);\n"
    "    if (!conn) return -EBADF;\n"
    "    return backend()->ioctl(conn, (enum vgpu_selector)sel, arg, size);\n"
    "}\n\n"
    "void *vgpu_mmap(int fd, uint64_t token, size_t size)",
)

# 2b. vgpu/vgpu_iokit.c: log bundle load and iokit_open directly to /dev/console (SWEETLOG)
patch_file(
    "vgpu/vgpu_iokit.c",
    "static int iokit_open(void **out)\n{",
    "#include <fcntl.h>\n#include <stdio.h>\n#include <string.h>\n#include <unistd.h>\n"
    "static void ansuz_con_log(const char *msg) {\n"
    "    int fd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "    if (fd >= 0) { (void)write(fd, msg, strlen(msg)); close(fd); }\n"
    "}\n"
    "__attribute__((constructor)) static void ansuz_bundle_ctor(void) {\n"
    "    char b[128];\n"
    "    snprintf(b, sizeof b, \"VMG[%s:%d]: MappleMTLDriver.bundle loaded!\\n\", getprogname(), (int)getpid());\n"
    "    ansuz_con_log(b);\n"
    "    if (strcmp(getprogname(), \"backboardd\") == 0) {\n"
    "        int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "        if (cfd >= 0) { dup2(cfd, 2); close(cfd); }\n"
    "    }\n"
    "}\n\n"
    "static int iokit_open(void **out)\n{\n"
    "    ansuz_con_log(\"VMG: iokit_open(MappleGPUAccelerator)\\n\");",
)

# 3. libdrm-xnu/src/xf86drm_xnu.c: support Panthor CSF when kernel reports name=="panthor"
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    '#include "../../vgpu/vgpu.h"',
    '#include "libdrm/panthor_drm.h"\n#include "../../vgpu/vgpu.h"\n\n'
    "/* Ansuz Mali-G615 MC2 Panthor CSF selector IDs (matches iokit/Kernel/arm/AnsuzGPU.h) */\n"
    "enum ansuz_panthor_sel {\n"
    "    AP_SEL_GET_VERSION = 0, AP_SEL_DEV_QUERY, AP_SEL_VM_CREATE, AP_SEL_VM_DESTROY,\n"
    "    AP_SEL_VM_BIND, AP_SEL_VM_GET_STATE, AP_SEL_BO_CREATE, AP_SEL_BO_MMAP_OFFSET,\n"
    "    AP_SEL_GEM_CLOSE, AP_SEL_GROUP_CREATE, AP_SEL_GROUP_DESTROY, AP_SEL_GROUP_SUBMIT,\n"
    "    AP_SEL_GROUP_GET_STATE, AP_SEL_TILER_HEAP_CREATE, AP_SEL_TILER_HEAP_DESTROY,\n"
    "    AP_SEL_BO_SYNC, AP_SEL_IMPORT_IOSURFACE, AP_SEL_SYNCOBJ_CREATE, AP_SEL_SYNCOBJ_DESTROY,\n"
    "    AP_SEL_SYNCOBJ_WAIT, AP_SEL_SYNCOBJ_RESET, AP_SEL_SYNCOBJ_SIGNAL, AP_SEL_SYNCOBJ_TRANSFER,\n"
    "};\n"
    "static int g_is_panthor = -1;\n"
    "static bool is_panthor_fd(int fd) {\n"
    "    if (g_is_panthor < 0) {\n"
    "        struct vgpu_version v = {0};\n"
    "        if (vgpu_ioctl(fd, VGPU_SEL_GET_VERSION, &v) == 0)\n"
    "            g_is_panthor = (strcmp(v.name, \"panthor\") == 0) ? 1 : 0;\n"
    "    }\n"
    "    return g_is_panthor == 1;\n"
    "}",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "int drmIoctl(int fd, unsigned long request, void *arg)\n{\n    enum vgpu_selector sel;",
    "int drmIoctl(int fd, unsigned long request, void *arg)\n{\n"
    "    if (is_panthor_fd(fd)) {\n"
    "        uint32_t psel = 0xffffffffu;\n"
    "        size_t psz = 0;\n"
    "        switch (request) {\n"
    "        case DRM_IOCTL_PANTHOR_DEV_QUERY:          psel = AP_SEL_DEV_QUERY;          psz = sizeof(struct drm_panthor_dev_query); break;\n"
    "        case DRM_IOCTL_PANTHOR_VM_CREATE:          psel = AP_SEL_VM_CREATE;          psz = sizeof(struct drm_panthor_vm_create); break;\n"
    "        case DRM_IOCTL_PANTHOR_VM_DESTROY:         psel = AP_SEL_VM_DESTROY;         psz = sizeof(struct drm_panthor_vm_destroy); break;\n"
    "        case DRM_IOCTL_PANTHOR_VM_BIND:            psel = AP_SEL_VM_BIND;            psz = sizeof(struct drm_panthor_vm_bind); break;\n"
    "        case DRM_IOCTL_PANTHOR_VM_GET_STATE:       psel = AP_SEL_VM_GET_STATE;       psz = sizeof(struct drm_panthor_vm_get_state); break;\n"
    "        case DRM_IOCTL_PANTHOR_BO_CREATE:          psel = AP_SEL_BO_CREATE;          psz = sizeof(struct drm_panthor_bo_create); break;\n"
    "        case DRM_IOCTL_PANTHOR_BO_MMAP_OFFSET:     psel = AP_SEL_BO_MMAP_OFFSET;     psz = sizeof(struct drm_panthor_bo_mmap_offset); break;\n"
    "        case DRM_IOCTL_GEM_CLOSE:                  psel = AP_SEL_GEM_CLOSE;          psz = sizeof(struct drm_gem_close); break;\n"
    "        case DRM_IOCTL_PANTHOR_GROUP_CREATE:       psel = AP_SEL_GROUP_CREATE;       psz = sizeof(struct drm_panthor_group_create); break;\n"
    "        case DRM_IOCTL_PANTHOR_GROUP_DESTROY:      psel = AP_SEL_GROUP_DESTROY;      psz = sizeof(struct drm_panthor_group_destroy); break;\n"
    "        case DRM_IOCTL_PANTHOR_GROUP_SUBMIT:       psel = AP_SEL_GROUP_SUBMIT;       psz = sizeof(struct drm_panthor_group_submit); break;\n"
    "        case DRM_IOCTL_PANTHOR_GROUP_GET_STATE:    psel = AP_SEL_GROUP_GET_STATE;    psz = sizeof(struct drm_panthor_group_get_state); break;\n"
    "        case DRM_IOCTL_PANTHOR_TILER_HEAP_CREATE:  psel = AP_SEL_TILER_HEAP_CREATE;  psz = sizeof(struct drm_panthor_tiler_heap_create); break;\n"
    "        case DRM_IOCTL_PANTHOR_TILER_HEAP_DESTROY: psel = AP_SEL_TILER_HEAP_DESTROY; psz = sizeof(struct drm_panthor_tiler_heap_destroy); break;\n"
    "        case DRM_IOCTL_PANTHOR_BO_SYNC:            psel = AP_SEL_BO_SYNC;            psz = sizeof(struct drm_panthor_bo_sync); break;\n"
    "        case DRM_IOCTL_SYNCOBJ_CREATE:             psel = AP_SEL_SYNCOBJ_CREATE;     psz = sizeof(struct drm_syncobj_create); break;\n"
    "        case DRM_IOCTL_SYNCOBJ_DESTROY:            psel = AP_SEL_SYNCOBJ_DESTROY;    psz = sizeof(struct drm_syncobj_destroy); break;\n"
    "        case DRM_IOCTL_SYNCOBJ_WAIT:               psel = AP_SEL_SYNCOBJ_WAIT;       psz = sizeof(struct drm_syncobj_wait); break;\n"
    "        case DRM_IOCTL_SYNCOBJ_RESET:              psel = AP_SEL_SYNCOBJ_RESET;      psz = sizeof(struct drm_syncobj_array); break;\n"
    "        case DRM_IOCTL_SYNCOBJ_SIGNAL:             psel = AP_SEL_SYNCOBJ_SIGNAL;     psz = sizeof(struct drm_syncobj_array); break;\n"
    "        case DRM_IOCTL_PANTHOR_BO_SET_LABEL:       return 0;\n"
    "        case DRM_IOCTL_PANTHOR_SET_USER_MMIO_OFFSET: return 0;\n"
    "        case DRM_IOCTL_GET_CAP: {\n"
    "            struct drm_get_cap *cap = (struct drm_get_cap *)arg;\n"
    "            cap->value = 1;\n"
    "            return 0;\n"
    "        }\n"
    "        case 0xc0086202u: { /* DMA_BUF_IOCTL_EXPORT_SYNC_FILE */\n"
    "            struct { uint32_t flags; int32_t fd; } *esf = arg;\n"
    "            esf->fd = open(\"/dev/null\", O_RDONLY | O_CLOEXEC);\n"
    "            if (esf->fd < 0) { errno = EMFILE; return -1; }\n"
    "            return 0;\n"
    "        }\n"
    "        case 0x40086203u:\n"
    "        case 0x80086203u: { /* DMA_BUF_IOCTL_IMPORT_SYNC_FILE (Linux / Darwin) */\n"
    "            return 0;\n"
    "        }\n"
    "        default: {\n"
    "            static int unk_log = 0;\n"
    "            if (unk_log < 16) {\n"
    "                unk_log++;\n"
    "                char eb[128];\n"
    "                snprintf(eb, sizeof eb, \"VMG[%s]: UNK panthor ioctl req=0x%lx\\n\", getprogname(), request);\n"
    "                int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "                if (cfd >= 0) { (void)write(cfd, eb, strlen(eb)); close(cfd); }\n"
    "            }\n"
    "            errno = ENOSYS; return -1;\n"
    "        }\n"
    "        }\n"
    "        if (psel == AP_SEL_GEM_CLOSE) {\n"
    "            map_cache_drop(fd, ((struct drm_gem_close *)arg)->handle);\n"
    "            bo_forget(fd, ((struct drm_gem_close *)arg)->handle);\n"
    "        }\n"
    "        int pr = vgpu_raw_ioctl(fd, psel, arg, psz);\n"
    "        if (pr < 0) {\n"
    "            static int err_log = 0;\n"
    "            if (err_log < 24) {\n"
    "                err_log++;\n"
    "                char eb[128];\n"
    "                snprintf(eb, sizeof eb, \"VMG[%s]: panthor ioctl sel=%u req=0x%lx -> %d\\n\",\n"
    "                         getprogname(), psel, request, pr);\n"
    "                int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "                if (cfd >= 0) { (void)write(cfd, eb, strlen(eb)); close(cfd); }\n"
    "            }\n"
    "        }\n"
    "        return ret_errno(pr);\n"
    "    }\n"
    "    enum vgpu_selector sel;",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    '    d->version_major = 1;\n    d->version_minor = 5;\n    d->version_patchlevel = 0;\n    d->name = strdup("panfrost");',
    '    bool pt = (strcmp(v.name, "panthor") == 0);\n'
    '    g_is_panthor = pt ? 1 : 0;\n'
    '    d->version_major = 1;\n'
    '    d->version_minor = pt ? 4 : 5;\n'
    '    d->version_patchlevel = 0;\n'
    '    d->name = strdup(pt ? "panthor" : "panfrost");',
)

# 4. Also route drmCloseBufferHandle, drmPrimeFDToHandle, and all drmSyncobj* calls in Panthor mode
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    int r = vgpu_ioctl(fd, VGPU_SEL_GEM_CLOSE, &c);",
    "    int r = is_panthor_fd(fd)\n"
    "        ? vgpu_raw_ioctl(fd, AP_SEL_GEM_CLOSE, &c, sizeof c)\n"
    "        : vgpu_ioctl(fd, VGPU_SEL_GEM_CLOSE, &c);",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "static void flush_fd(int fd)\n{",
    "static void flush_fd(int fd)\n{\n    if (is_panthor_fd(fd)) return;",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    if (sf.is_user) {\n"
    "        struct vgpu_import_userptr u = { .addr = sf.addr, .size = sf.size };",
    "    if (sf.is_user) {\n"
    "        if (is_panthor_fd(fd)) { errno = ENOTSUP; return -ENOTSUP; }\n"
    "        struct vgpu_import_userptr u = { .addr = sf.addr, .size = sf.size };",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "int drmPrimeHandleToFD(int fd, uint32_t handle, uint32_t flags, int *prime_fd)\n"
    "{\n"
    "    // Exporting BOs as dma-bufs has no XNU equivalent here (sharing goes through IOSurfaces created by Metal).\n"
    "    (void)fd; (void)handle; (void)flags; (void)prime_fd;\n"
    "    errno = ENOSYS;\n"
    "    return -ENOSYS;\n"
    "}",
    "int drmPrimeHandleToFD(int fd, uint32_t handle, uint32_t flags, int *prime_fd)\n"
    "{\n"
    "    (void)flags;\n"
    "    int pfd = vmg_drm_bo_fd(fd, handle);\n"
    "    if (pfd < 0) { errno = EMFILE; return -EMFILE; }\n"
    "    *prime_fd = pfd;\n"
    "    return 0;\n"
    "}",
)

patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    struct vgpu_import_iosurface im = { .surface_id = sf.surface, .plane = sf.plane };\n"
    "    flush_fd(fd);\n"
    "    int r = vgpu_ioctl(fd, VGPU_SEL_IMPORT_IOSURFACE, &im);",
    "    if (is_panthor_fd(fd)) {\n"
    "        struct { uint32_t surface_id, plane, handle, pad; uint64_t size; } pim = { sf.surface, sf.plane, 0, 0, 0 };\n"
    "        int pr = vgpu_raw_ioctl(fd, AP_SEL_IMPORT_IOSURFACE, &pim, sizeof pim);\n"
    "        if (pr) { errno = -pr; return pr; }\n"
    "        pthread_mutex_lock(&g_bo_lock);\n"
    "        BOInfo *b = bo_info(fd, pim.handle, true);\n"
    "        if (b) { b->in_page = 0; b->surface = sf.surface; b->plane = sf.plane; }\n"
    "        pthread_mutex_unlock(&g_bo_lock);\n"
    "        *handle = pim.handle;\n"
    "        return 0;\n"
    "    }\n"
    "    struct vgpu_import_iosurface im = { .surface_id = sf.surface, .plane = sf.plane };\n"
    "    flush_fd(fd);\n"
    "    int r = vgpu_ioctl(fd, VGPU_SEL_IMPORT_IOSURFACE, &im);",
)

# 4b. Route all drmSyncobj* calls in xf86drm_xnu.c to AP_SEL_SYNCOBJ_* in Panthor mode
for old_call, ap_sel, sz_expr in [
    ("vgpu_ioctl(fd, VGPU_SEL_SYNCOBJ_CREATE, &c)", "AP_SEL_SYNCOBJ_CREATE", "sizeof c"),
    ("vgpu_ioctl(fd, VGPU_SEL_SYNCOBJ_DESTROY, &d)", "AP_SEL_SYNCOBJ_DESTROY", "sizeof d"),
    ("vgpu_ioctl(f.dev, VGPU_SEL_SYNCOBJ_DESTROY, &d)", "AP_SEL_SYNCOBJ_DESTROY", "sizeof d"),
    ("vgpu_ioctl(g_sync[0].dev, VGPU_SEL_SYNCOBJ_DESTROY, &d)", "AP_SEL_SYNCOBJ_DESTROY", "sizeof d"),
    ("vgpu_ioctl(fd, VGPU_SEL_SYNCOBJ_WAIT, &w)", "AP_SEL_SYNCOBJ_WAIT", "sizeof w"),
    ("vgpu_ioctl(fd, VGPU_SEL_SYNCOBJ_RESET, &a)", "AP_SEL_SYNCOBJ_RESET", "sizeof a"),
    ("vgpu_ioctl(fd, VGPU_SEL_SYNCOBJ_TRANSFER, &t)", "AP_SEL_SYNCOBJ_TRANSFER", "sizeof t"),
]:
    p = os.path.join(ROOT, "libdrm-xnu/src/xf86drm_xnu.c")
    s = open(p, "r").read()
    fd_arg = old_call.split("(")[1].split(",")[0]
    arg_expr = old_call.split(",")[-1].rstrip(")").strip()
    repl = f"(is_panthor_fd({fd_arg}) ? vgpu_raw_ioctl({fd_arg}, {ap_sel}, {arg_expr}, {sz_expr}) : {old_call})"
    assert old_call in s, f"missing {old_call}"
    open(p, "w").write(s.replace(old_call, repl))
print("patched: libdrm-xnu/src/xf86drm_xnu.c (syncobj panthor routing)")

# 4c. Implement drmSyncobjTimelineWait & drmSyncobjTransfer for Panthor mode
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "int drmSyncobjTimelineWait(int fd, uint32_t *handles, uint64_t *points, unsigned num_handles, int64_t timeout_nsec,\n"
    "                           unsigned flags, uint32_t *first_signaled)\n"
    "{ (void)fd; (void)handles; (void)points; (void)num_handles; (void)timeout_nsec; (void)flags; (void)first_signaled; errno = ENOSYS; return -ENOSYS; }\n"
    "int drmSyncobjTransfer(int fd, uint32_t dst_handle, uint64_t dst_point, uint32_t src_handle, uint64_t src_point, uint32_t flags)\n"
    "{ (void)fd; (void)dst_handle; (void)dst_point; (void)src_handle; (void)src_point; (void)flags; errno = ENOSYS; return -ENOSYS; }",
    "int drmSyncobjTimelineWait(int fd, uint32_t *handles, uint64_t *points, unsigned num_handles, int64_t timeout_nsec,\n"
    "                           unsigned flags, uint32_t *first_signaled)\n"
    "{\n"
    "    (void)points;\n"
    "    if (is_panthor_fd(fd))\n"
    "        return drmSyncobjWait(fd, handles, num_handles, timeout_nsec, flags, first_signaled);\n"
    "    errno = ENOSYS; return -ENOSYS;\n"
    "}\n"
    "int drmSyncobjTransfer(int fd, uint32_t dst_handle, uint64_t dst_point, uint32_t src_handle, uint64_t src_point, uint32_t flags)\n"
    "{\n"
    "    (void)dst_point; (void)src_point; (void)flags;\n"
    "    if (is_panthor_fd(fd)) {\n"
    "        struct vgpu_syncobj_transfer t = { .src = src_handle, .dst = dst_handle };\n"
    "        int r = vgpu_raw_ioctl(fd, AP_SEL_SYNCOBJ_TRANSFER, &t, sizeof t);\n"
    "        if (r) errno = -r;\n"
    "        return r;\n"
    "    }\n"
    "    errno = ENOSYS; return -ENOSYS;\n"
    "}",
)

# 4c2. Accept already-signaled sync_file fds (from DMA_BUF_IOCTL_EXPORT_SYNC_FILE) in drmSyncobjImportSyncFile
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    if (!f.fd) { errno = EINVAL; return -EINVAL; }",
    "    if (!f.fd) {\n"
    "        if (is_panthor_fd(fd)) {\n"
    "            uint32_t h = handle;\n"
    "            struct drm_syncobj_array sa = { .handles = (uintptr_t)&h, .count_handles = 1 };\n"
    "            vgpu_raw_ioctl(fd, AP_SEL_SYNCOBJ_SIGNAL, &sa, sizeof sa);\n"
    "            return 0;\n"
    "        }\n"
    "        errno = EINVAL; return -EINVAL;\n"
    "    }",
)

# 4d. Log drmMap failures to /dev/console
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    void *p = vgpu_mmap(fd, (uint64_t)handle, map_size);\n    if (!p) return -errno;",
    "    void *p = vgpu_mmap(fd, (uint64_t)handle, map_size);\n"
    "    if (!p) {\n"
    "        int e = errno;\n"
    "        char eb[128];\n"
    "        snprintf(eb, sizeof eb, \"VMG[%s]: drmMap(handle=0x%x sz=%zu) failed err=%d\\n\", getprogname(), (unsigned)handle, map_size, e);\n"
    "        int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "        if (cfd >= 0) { (void)write(cfd, eb, strlen(eb)); close(cfd); }\n"
    "        return -e;\n"
    "    }",
)

# 4e. Log vmg_device_create success/failure to /dev/console (and enable Mesa log for vmprobe + backboardd)
patch_file(
    "driver/vmg_screen.c",
    "        dev->screen = panfrost_create_screen(dev->fd, &config, NULL);",
    "        if (strcmp(getprogname(), \"vmprobe\") == 0 || strcmp(getprogname(), \"backboardd\") == 0) {\n"
    "            setenv(\"MESA_LOG_FILE\", \"/dev/console\", 0);\n"
    "            setenv(\"MESA_LOG_LEVEL\", \"warning\", 0);\n"
    "        }\n"
    "        dev->screen = panfrost_create_screen(dev->fd, &config, NULL);",
)
# 4f. Disable Extended XR10 formats so backboardd creates linear BGRA (0x42475241, planes=0, bpr=4608)
# instead of 2-plane compressed/XR10 'b3a8' (0x62336138) which SweetFB cannot blit and vmg_screen.c rejects.
patch_file(
    "driver/metal/VMDevice.m",
    "- (BOOL)areRasterOrderGroupsSupported { return NO; }",
    "- (BOOL)areRasterOrderGroupsSupported { return NO; }\n"
    "- (BOOL)supportsExtendedXR10Formats { return NO; }\n"
    "- (BOOL)isExtendedXR10FormatsSupported { return NO; }",
)
patch_file(
    "driver/vmg_screen.c",
    "    texture_template(dev, d, &templ);\n"
    "    if (templ.format == PIPE_FORMAT_NONE) return NULL;\n"
    "    if ((d->mtl_format == 554 || d->mtl_format == 555) && !d->rotation)",
    "    texture_template(dev, d, &templ);\n"
    "    if (strcmp(getprogname(), \"backboardd\") == 0) {\n"
    "        static int bb_pre_log = 0;\n"
    "        if (bb_pre_log < 16) {\n"
    "            bb_pre_log++;\n"
    "            char pbuf[192];\n"
    "            snprintf(pbuf, sizeof pbuf, \"VMG[bb]: iosurf_in id=%u pl=%u mtl=%u %ux%u rot=%u pipe=%d\\n\",\n"
    "                     surface_id, plane, d->mtl_format, d->width, d->height, d->rotation, (int)templ.format);\n"
    "            int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "            if (cfd >= 0) { (void)write(cfd, pbuf, strlen(pbuf)); close(cfd); }\n"
    "        }\n"
    "    }\n"
    "    if (templ.format == PIPE_FORMAT_NONE) return NULL;\n"
    "    if ((d->mtl_format == 552 || d->mtl_format == 553 || d->mtl_format == 554 || d->mtl_format == 555) && !d->rotation)",
)
patch_file(
    "driver/vmg_screen.c",
    "        if (wh.stride && !(wh.stride & 63) && !kernel_switch(\"kern.mapple_gpu_surf_copy\"))\n"
    "            res = dev->screen->resource_from_handle(dev->screen, &templ, &wh, PIPE_HANDLE_USAGE_FRAMEBUFFER_WRITE);",
    "        if (wh.stride && !(wh.stride & 63) && !kernel_switch(\"kern.mapple_gpu_surf_copy\"))\n"
    "            res = dev->screen->resource_from_handle(dev->screen, &templ, &wh, PIPE_HANDLE_USAGE_FRAMEBUFFER_WRITE);\n"
    "        if (strcmp(getprogname(), \"backboardd\") == 0) {\n"
    "            static int bb_imp_log = 0;\n"
    "            if (bb_imp_log < 12) {\n"
    "                bb_imp_log++;\n"
    "                char bbuf[192];\n"
    "                snprintf(bbuf, sizeof bbuf, \"VMG[bb]: surf=%u pl=%u %ux%u bpr=%u fmt=0x%x tex=%ux%u -> %s\\n\",\n"
    "                         surface_id, plane, sw, sh, wh.stride, sfmt, templ.width0, templ.height0, res ? \"DIRECT\" : \"COPY\");\n"
    "                int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY);\n"
    "                if (cfd >= 0) { (void)write(cfd, bbuf, strlen(bbuf)); close(cfd); }\n"
    "            }\n"
    "        }",
)
patch_file(
    "driver/vmg_screen.c",
    "    if (!dev->screen) {\n        snprintf(error, error_size, \"%s: screen creation failed\", which);",
    "    if (!dev->screen) {\n"
    "        snprintf(error, error_size, \"%s: screen creation failed\", which);\n"
    "        { int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY); if (cfd >= 0) { char eb[192]; snprintf(eb, sizeof eb, \"VMG[%s]: %s\\n\", getprogname(), error); (void)write(cfd, eb, strlen(eb)); close(cfd); } }",
)
patch_file(
    "driver/vmg_screen.c",
    "    snprintf(info->name, sizeof info->name, \"%s\", dev->screen->get_name(dev->screen));",
    "    snprintf(info->name, sizeof info->name, \"%s\", dev->screen->get_name(dev->screen));\n"
    "    { int cfd = open(\"/dev/console\", O_WRONLY | O_NOCTTY); if (cfd >= 0) { char eb[192]; snprintf(eb, sizeof eb, \"VMG[%s]: screen ready: %s\\n\", getprogname(), info->name); (void)write(cfd, eb, strlen(eb)); close(cfd); } }",
)

# 4f. Fix ARC double-release in ios/vmprobe.m when initWithAcceleratorPort: returns nil
patch_file(
    "ios/vmprobe.m",
    "int main(int argc, char **argv) { @autoreleasepool {",
    "@interface NSObject (VMProbeInit)\n- (instancetype)initWithAcceleratorPort:(uint32_t)port;\n@end\n\n"
    "int main(int argc, char **argv) { @autoreleasepool {",
)
patch_file(
    "ios/vmprobe.m",
    "    id dev = cls ? [[cls alloc] performSelector:@selector(initWithAcceleratorPort:) withObject:nil] : nil;",
    "    id dev = cls ? [[cls alloc] initWithAcceleratorPort:0] : nil;",
)

# 5. Add Mesa 26.2.6 patch for panthor_kmod.c FLUSH_ID MMIO mapping via drmMap/drmUnmap on Apple/XNU
mesa_patch = os.path.join(ROOT, "mesa/patches/0010-panthor-xnu-flush-id-map.patch")
open(mesa_patch, "w").write(
    """XNU: map Panthor LATEST_FLUSH_ID MMIO page via drmMap/drmUnmap instead of os_mmap on device fd.
diff --git a/src/panfrost/lib/kmod/panthor_kmod.c b/src/panfrost/lib/kmod/panthor_kmod.c
--- a/src/panfrost/lib/kmod/panthor_kmod.c
+++ b/src/panfrost/lib/kmod/panthor_kmod.c
@@ -301,8 +301,16 @@ panthor_kmod_dev_create(int fd, uint32_t flags,
       }
    }
 
+#ifdef __APPLE__
+   {
+      drmAddress addr = NULL;
+      panthor_dev->flush_id =
+         drmMap(fd, 0x20000u, getpagesize(), &addr) ? MAP_FAILED : addr;
+   }
+#else
    panthor_dev->flush_id = os_mmap(0, getpagesize(), PROT_READ, MAP_SHARED, fd,
                                    DRM_PANTHOR_USER_FLUSH_ID_MMIO_OFFSET);
+#endif
    if (panthor_dev->flush_id == MAP_FAILED) {
       mesa_loge("failed to mmap the LATEST_FLUSH_ID register (err=%d)", errno);
       goto err_free_dev;
@@ -347,7 +355,11 @@ panthor_kmod_dev_destroy(struct pan_kmod_dev *dev)
    struct panthor_kmod_dev *panthor_dev =
       container_of(dev, struct panthor_kmod_dev, base);
 
+#ifdef __APPLE__
+   drmUnmap(panthor_dev->flush_id, getpagesize());
+#else
    os_munmap(panthor_dev->flush_id, getpagesize());
+#endif
    pan_kmod_dev_cleanup(dev);
    pan_kmod_free(dev->allocator, panthor_dev);
 }
"""
)
print(f"wrote: {mesa_patch}")

# 6. Install native Valhall v11 (Mali-G615 / G715) Mesa patch & add v11 to mesa/build.sh
import shutil
v11_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "0011-panfrost-v11-mali-g615.patch")
v11_dst = os.path.join(ROOT, "mesa/patches/0011-panfrost-v11-mali-g615.patch")
shutil.copyfile(v11_src, v11_dst)
print(f"copied: {v11_dst}")

patch_file(
    "mesa/build.sh",
    "for v in 4 5 6 7 9 10 12 13 14; do",
    "for v in 4 5 6 7 9 10 11 12 13 14; do",
)


# 7. Fix fd-table leak in libdrm-xnu: Mesa close()s prime/surface fds directly, so g_surf[] entries were never freed.
#    After 256 exports (one per panfrost_batch_submit touching a shared BO) drmPrimeHandleToFD failed with EMFILE and
#    every later batch failed (backboardd frozen on the boot progress bar). A freshly returned fd number cannot belong
#    to any live entry, so drop stale entries with the same number; if the table is full, reclaim closed fds.
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "static pthread_mutex_t g_surf_lock = PTHREAD_MUTEX_INITIALIZER;\n",
    "static pthread_mutex_t g_surf_lock = PTHREAD_MUTEX_INITIALIZER;\n"
    "\n"
    "// Called with g_surf_lock held, for an fd the kernel just returned: returns a free slot or -1.\n"
    "static int surf_slot_for(int fd)\n"
    "{\n"
    "    int free_i = -1;\n"
    "    for (unsigned i = 0; i < 256; i++) {\n"
    "        if (g_surf[i].fd == fd) g_surf[i].fd = 0;   // stale: that fd number was closed and is now reused\n"
    "        if (!g_surf[i].fd && free_i < 0) free_i = (int)i;\n"
    "    }\n"
    "    if (free_i >= 0) return free_i;\n"
    "    for (unsigned i = 0; i < 256; i++)              // full: reclaim entries whose fd was closed\n"
    "        if (fcntl(g_surf[i].fd, F_GETFD) == -1 && errno == EBADF) { g_surf[i].fd = 0; if (free_i < 0) free_i = (int)i; }\n"
    "    return free_i;\n"
    "}\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    for (unsigned i = 0; i < 256; i++) if (!g_surf[i].fd) { g_surf[i] = (SurfaceFd){ fd, surface_id, plane }; break; }\n",
    "    int si = surf_slot_for(fd);\n"
    "    if (si >= 0) g_surf[si] = (SurfaceFd){ fd, surface_id, plane };\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    unsigned i = 0;\n"
    "    for (; i < 256 && g_surf[i].fd; i++) {}\n"
    "    if (i < 256) g_surf[i] = (SurfaceFd){ .fd = fd, .is_user = true, .addr = addr, .size = size };\n"
    "    pthread_mutex_unlock(&g_surf_lock);\n"
    "    if (i == 256) { close(fd); return -1; }\n",
    "    int i = surf_slot_for(fd);\n"
    "    if (i >= 0) g_surf[i] = (SurfaceFd){ .fd = fd, .is_user = true, .addr = addr, .size = size };\n"
    "    pthread_mutex_unlock(&g_surf_lock);\n"
    "    if (i < 0) { close(fd); return -1; }\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    unsigned i = 0;\n"
    "    for (; i < 256 && g_surf[i].fd; i++) {}\n"
    "    if (i < 256) g_surf[i] = (SurfaceFd){ fd, 0, 0, true, handle };\n"
    "    pthread_mutex_unlock(&g_surf_lock);\n"
    "    if (i == 256) { close(fd); return -1; }\n",
    "    int i = surf_slot_for(fd);\n"
    "    if (i >= 0) g_surf[i] = (SurfaceFd){ fd, 0, 0, true, handle };\n"
    "    pthread_mutex_unlock(&g_surf_lock);\n"
    "    if (i < 0) { close(fd); return -1; }\n",
)

# 8. Write-combined BO mappings (kernel patch 0091). The cache mode of an IOConnectMapMemory64 mapping comes from
#    the caller's options (IOUserClient::mapClientMemory64 keeps the caller's kIOMapCacheMask bits), so map BOs
#    write-combined here, which is what Mesa expects (Panthor < 1.7: no WB_MMAP, no BO_SYNC). libdrm marks such BOs
#    at BO_CREATE with the private flag bit 31, so the kernel can skip its CPU cache maintenance for them, and asks
#    vgpu for a write-combined mapping with token bit 32. Imported IOSurfaces and the FLUSH_ID page stay cached.
patch_file(
    "vgpu/vgpu_iokit.c",
    "    kern_return_t kr = IOConnectMapMemory64(c->conn, (uint32_t)token, mach_task_self(), &addr, &len, kIOMapAnywhere);\n",
    "#ifndef kIOMapWriteCombineCache\n"
    "#define kIOMapWriteCombineCache 0x00000400   /* kIOWriteCombineCache << kIOMapCacheShift */\n"
    "#endif\n"
    "    // token bit 32: libdrm-xnu created this BO for a write-combined mapping (kernel patch 0091)\n"
    "    uint32_t mopt = kIOMapAnywhere | ((token >> 32) & 1u ? kIOMapWriteCombineCache : 0u);\n"
    "    token &= 0xffffffffu;\n"
    "    kern_return_t kr = IOConnectMapMemory64(c->conn, (uint32_t)token, mach_task_self(), &addr, &len, mopt);\n"
    "    if (kr != kIOReturnSuccess && mopt != kIOMapAnywhere) {\n"
    "        static int wc_fail_log = 0;\n"
    "        if (wc_fail_log++ < 4) ansuz_con_log(\"VMG: write-combined BO map failed, mapping cached: boot with ansuz_gpu_wc=0\\n\");\n"
    "        addr = 0; len = size;\n"
    "        kr = IOConnectMapMemory64(c->conn, (uint32_t)token, mach_task_self(), &addr, &len, kIOMapAnywhere);\n"
    "    }\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "int drmIoctl(int fd, unsigned long request, void *arg)\n",
    "// BOs created for a write-combined mapping (kernel patch 0091): g_wc_fd[handle] == fd + 1.\n"
    "#define ANSUZ_WC_MAX_HANDLE 4096u\n"
    "static int g_wc_fd[ANSUZ_WC_MAX_HANDLE + 1];\n"
    "\n"
    "int drmIoctl(int fd, unsigned long request, void *arg)\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "        int pr = vgpu_raw_ioctl(fd, psel, arg, psz);\n",
    "        // Mark BOs that Mesa will map without WB_MMAP: the kernel then skips CPU cache maintenance for them, and\n"
    "        // drmMap maps them write-combined. Bit 31 is private to libdrm-xnu <-> AnsuzGPU (patch 0091).\n"
    "        uint32_t ansuz_wc_flag = 0;\n"
    "        if (psel == AP_SEL_BO_CREATE && !strcmp(vgpu_backend_name(), \"iokit\")) {\n"
    "            struct drm_panthor_bo_create *bc = (struct drm_panthor_bo_create *)arg;\n"
    "            if (!(bc->flags & (DRM_PANTHOR_BO_WB_MMAP | DRM_PANTHOR_BO_NO_MMAP))) { ansuz_wc_flag = 1u << 31; bc->flags |= ansuz_wc_flag; }\n"
    "        }\n"
    "        if (psel == AP_SEL_GEM_CLOSE) {\n"
    "            uint32_t ch = ((struct drm_gem_close *)arg)->handle;\n"
    "            if (ch <= ANSUZ_WC_MAX_HANDLE && g_wc_fd[ch] == fd + 1) g_wc_fd[ch] = 0;\n"
    "        }\n"
    "        int pr = vgpu_raw_ioctl(fd, psel, arg, psz);\n"
    "        if (ansuz_wc_flag) {\n"
    "            struct drm_panthor_bo_create *bc = (struct drm_panthor_bo_create *)arg;\n"
    "            bc->flags &= ~ansuz_wc_flag;\n"
    "            if (pr == 0 && bc->handle <= ANSUZ_WC_MAX_HANDLE) g_wc_fd[bc->handle] = fd + 1;\n"
    "        } else if (psel == AP_SEL_BO_CREATE && pr == 0) {\n"
    "            uint32_t ch = ((struct drm_panthor_bo_create *)arg)->handle;\n"
    "            if (ch <= ANSUZ_WC_MAX_HANDLE && g_wc_fd[ch] == fd + 1) g_wc_fd[ch] = 0;\n"
    "        }\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    void *p = vgpu_mmap(fd, (uint64_t)handle, map_size);\n",
    "    uint64_t map_token = (uint64_t)handle;\n"
    "    if (handle <= ANSUZ_WC_MAX_HANDLE && g_wc_fd[handle] == fd + 1) map_token |= 1ull << 32;   // write-combined\n"
    "    void *p = vgpu_mmap(fd, map_token, map_size);\n",
)
patch_file(
    "libdrm-xnu/src/xf86drm_xnu.c",
    "    map_cache_drop(fd, handle);     // before the close: IOConnectUnmapMemory64 needs the handle alive\n",
    "    map_cache_drop(fd, handle);     // before the close: IOConnectUnmapMemory64 needs the handle alive\n"
    "    if (handle <= ANSUZ_WC_MAX_HANDLE && g_wc_fd[handle] == fd + 1) g_wc_fd[handle] = 0;\n",
)
