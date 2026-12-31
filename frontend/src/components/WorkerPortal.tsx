import { useEffect, useRef, useState } from "react";
import { Camera, CheckCircle2, Clock, MapPin, RefreshCw, ShieldAlert, Upload, Video, Wrench, X } from "lucide-react";
import { api } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ToastBanner, type ToastMessage } from "@/components/ui/toast";

type PortalData = Awaited<ReturnType<typeof api.getMyWorkerPortal>>;

type PickedPhoto = {
  name: string;
  dataUrl: string;
  source: "live_camera" | "file_upload";
  gps?: { lat: number; lon: number; accuracy?: number } | null;
  takenAt?: string;
};

type CameraTarget = {
  dispatchId: number;
  grievanceCode: string;
  slot: "before" | "after";
};

function formatDeadline(iso?: string | null): string | null {
  if (!iso) return null;
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function compressImage(file: File): Promise<{ name: string; dataUrl: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const rawUrl = String(reader.result || "");
      const img = new Image();
      img.onload = () => {
        const maxW = 1024;
        const scale = img.width > maxW ? maxW / img.width : 1;
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(img.width * scale));
        canvas.height = Math.max(1, Math.round(img.height * scale));
        const ctx = canvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          resolve({
            name: file.name.replace(/\.[^.]+$/, ".jpg"),
            dataUrl: canvas.toDataURL("image/jpeg", 0.78),
          });
        } else {
          resolve({ name: file.name, dataUrl: rawUrl });
        }
      };
      img.onerror = () => resolve({ name: file.name, dataUrl: rawUrl });
      img.src = rawUrl;
    };
    reader.onerror = () => reject(new Error("Could not read image"));
    reader.readAsDataURL(file);
  });
}

export function WorkerPortal() {
  const [data, setData] = useState<PortalData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [toast, setToast] = useState<ToastMessage | null>(null);
  const [beforePhotos, setBeforePhotos] = useState<Record<string, { filename: string; data_url: string } | null>>({});
  const [pickedBefore, setPickedBefore] = useState<Record<number, PickedPhoto>>({});
  const [pickedAfter, setPickedAfter] = useState<Record<number, PickedPhoto>>({});
  const [captureMode, setCaptureMode] = useState<Record<number, "camera" | "file">>({});
  const [workNotes, setWorkNotes] = useState<Record<number, string>>({});

  // Live Camera + GPS Modal State
  const [cameraTarget, setCameraTarget] = useState<CameraTarget | null>(null);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [liveGps, setLiveGps] = useState<{ lat: number; lon: number; accuracy?: number } | null>(null);
  const [gpsStatus, setGpsStatus] = useState<"idle" | "locating" | "locked" | "error">("idle");
  const [gpsError, setGpsError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  function acquireGps() {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsStatus("error");
      setGpsError("Geolocation not supported on this device");
      return;
    }
    setGpsStatus("locating");
    setGpsError(null);

    const onSuccess = (pos: GeolocationPosition) => {
      setLiveGps({
        lat: Number(pos.coords.latitude.toFixed(6)),
        lon: Number(pos.coords.longitude.toFixed(6)),
        accuracy: Math.round(pos.coords.accuracy),
      });
      setGpsStatus("locked");
      setGpsError(null);
    };

    navigator.geolocation.getCurrentPosition(
      onSuccess,
      (err) => {
        if (err.code === err.PERMISSION_DENIED) {
          setGpsStatus("error");
          setGpsError("Location blocked — allow permission in browser");
          return;
        }
        // Fallback to network / Wi-Fi location (works indoors & on laptops)
        navigator.geolocation.getCurrentPosition(
          onSuccess,
          (err2) => {
            setGpsStatus("error");
            setGpsError(
              err2.code === err2.PERMISSION_DENIED
                ? "Location blocked — allow permission in browser"
                : "Could not get GPS fix — move outdoors or tap Retry"
            );
          },
          { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
        );
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 5000 }
    );
  }

  function stopCamera() {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((tr) => tr.stop());
      streamRef.current = null;
    }
    setCameraTarget(null);
    setCameraError(null);
    setLiveGps(null);
    setGpsStatus("idle");
    setGpsError(null);
  }

  async function openLiveCamera(target: CameraTarget) {
    setCameraTarget(target);
    setCameraError(null);
    setLiveGps(null);
    acquireGps();

    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        setCameraError("Camera API is unavailable. Use https:// or localhost, or switch to File Upload.");
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play().catch(() => {});
      }
    } catch {
      setCameraError("Camera access was denied or no camera found. Allow camera permission or switch to File Upload.");
    }
  }

  function snapLivePhoto() {
    if (!cameraTarget || !videoRef.current) return;
    const video = videoRef.current;
    if (!video.videoWidth || !video.videoHeight) return;

    const maxW = 1024;
    const scale = video.videoWidth > maxW ? maxW / video.videoWidth : 1;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    // Stamp tamper-evident watermark bar (GRV ID, Live GPS, Timestamp)
    const nowIso = new Date().toISOString();
    const displayTime = new Date(nowIso).toLocaleString();
    const gpsText = liveGps
      ? `GPS ${liveGps.lat.toFixed(5)}, ${liveGps.lon.toFixed(5)}${liveGps.accuracy ? ` (±${liveGps.accuracy}m)` : ""}`
      : "GPS unavailable";
    const barH = Math.max(36, Math.round(canvas.height * 0.085));
    ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
    ctx.fillRect(0, canvas.height - barH, canvas.width, barH);
    ctx.fillStyle = "#5eead4";
    const fontPx = Math.max(11, Math.round(canvas.width * 0.018));
    ctx.font = `bold ${fontPx}px sans-serif`;
    ctx.fillText(
      `LIVE CAMERA  •  ${cameraTarget.grievanceCode}  •  ${cameraTarget.slot.toUpperCase()}`,
      12,
      canvas.height - barH + fontPx + 4
    );
    ctx.fillStyle = "#f8fafc";
    ctx.font = `${Math.max(10, Math.round(fontPx * 0.88))}px monospace`;
    ctx.fillText(`${gpsText}  •  ${displayTime}`, 12, canvas.height - 8);

    const photo: PickedPhoto = {
      name: `${cameraTarget.grievanceCode}_${cameraTarget.slot}_live.jpg`,
      dataUrl: canvas.toDataURL("image/jpeg", 0.82),
      source: "live_camera",
      gps: liveGps,
      takenAt: nowIso,
    };

    if (cameraTarget.slot === "before") {
      setPickedBefore((prev) => ({ ...prev, [cameraTarget.dispatchId]: photo }));
    } else {
      setPickedAfter((prev) => ({ ...prev, [cameraTarget.dispatchId]: photo }));
    }
    setToast({
      kind: "success",
      text: liveGps
        ? `Live ${cameraTarget.slot} photo captured with GPS lock!`
        : `Live ${cameraTarget.slot} photo captured (GPS permission unavailable).`,
    });
    stopCamera();
  }

  useEffect(() => {
    return () => {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((tr) => tr.stop());
      }
    };
  }, []);

  async function loadPortal() {
    setLoading(true);
    try {
      const res = await api.getMyWorkerPortal();
      setData(res);
      setNowMs(Date.now());
      // Fetch citizen-uploaded before photos for active/offered jobs
      const activeCodes = res.jobs
        .filter((j) => j.status === "OFFERED" || j.status === "ACCEPTED")
        .map((j) => j.grievance_code);
      if (activeCodes.length > 0) {
        const fetched = await Promise.all(
          activeCodes.map((code) =>
            api
              .getBeforePhoto(code)
              .then((bp) => [code, bp.before_photo] as const)
              .catch(() => [code, null] as const)
          )
        );
        setBeforePhotos((prev) => {
          const next = { ...prev };
          for (const [code, photo] of fetched) {
            next[code] = photo ? { filename: photo.filename, data_url: photo.data_url } : null;
          }
          return next;
        });
      }
    } catch (err) {
      console.error("Worker portal load failed:", err);
      setToast({ kind: "error", text: "Could not load your assigned jobs." });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadPortal();
  }, []);

  // Live 1s countdown for incoming offers
  useEffect(() => {
    const hasOffered = data?.jobs.some((j) => j.status === "OFFERED");
    if (!hasOffered) return;
    const id = window.setInterval(() => {
      const now = Date.now();
      setNowMs(now);
      const expired = data?.jobs.some(
        (j) => j.status === "OFFERED" && now >= new Date(j.offer_expires_at).getTime()
      );
      if (expired) {
        window.clearInterval(id);
        void loadPortal();
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [data?.jobs]);

  if (loading && !data) {
    return (
      <div className="py-16 text-center text-sm font-medium text-slate-500">
        Loading Field Worker portal...
      </div>
    );
  }

  if (!data) {
    return (
      <Card className="mx-auto max-w-lg border-slate-200">
        <CardContent className="p-8 text-center text-sm text-slate-600">
          No field worker profile is linked to this account.
        </CardContent>
      </Card>
    );
  }

  const { worker, jobs } = data;
  const offeredJobs = jobs.filter((j) => j.status === "OFFERED");
  const activeJobs = jobs.filter((j) => j.status === "ACCEPTED");
  const doneJobs = jobs.filter((j) => j.status === "COMPLETED");

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {/* Worker Header & Availability Toggle */}
      <Card className="border-slate-200/80 bg-white shadow-sm">
        <CardContent className="flex flex-wrap items-center justify-between gap-4 p-5">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-teal-600 to-indigo-700 text-white shadow-sm">
              <Wrench className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">{worker.name}</h1>
              <p className="text-xs text-slate-500">
                {worker.department_name} ({worker.department_id}) · {worker.completed_count} jobs completed
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge
              variant={
                worker.status === "AVAILABLE" ? "success" : worker.status === "BUSY" ? "warning" : "neutral"
              }
            >
              {worker.status}
            </Badge>
            <Button
              size="sm"
              variant="outline"
              onClick={async () => {
                const next = worker.status === "OFFLINE" ? "AVAILABLE" : "OFFLINE";
                try {
                  await api.updateMyWorkerStatus(next);
                  await loadPortal();
                  setToast({ kind: "success", text: `Status updated to ${next}.` });
                } catch {
                  setToast({ kind: "error", text: "Could not update status." });
                }
              }}
              className="h-8 rounded-lg text-xs"
            >
              Go {worker.status === "OFFLINE" ? "Available" : "Offline"}
            </Button>
            <Button size="sm" variant="outline" onClick={loadPortal} className="h-8 rounded-lg text-xs">
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Incoming Timed Offers */}
      {offeredJobs.length > 0 && (
        <div className="space-y-3">
          <h2 className="flex items-center gap-2 text-sm font-bold text-amber-900">
            <Clock className="h-4 w-4 text-amber-600" />
            Incoming Job Offers ({offeredJobs.length})
          </h2>
          {offeredJobs.map((j) => {
            const leftSec = Math.max(0, Math.ceil((new Date(j.offer_expires_at).getTime() - nowMs) / 1000));
            const citPhoto = beforePhotos[j.grievance_code];
            return (
              <Card key={j.dispatch_id} className="border-amber-300 bg-amber-50/60 shadow-sm">
                <CardContent className="space-y-3 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold text-slate-800">{j.grievance_code}</span>
                    <span className="rounded-full bg-amber-600 px-2.5 py-0.5 font-mono text-xs font-bold text-white">
                      {leftSec}s left to accept
                    </span>
                  </div>
                  <p className="text-sm font-semibold text-slate-900">{j.ai_summary}</p>
                  <p className="flex items-center gap-1 text-xs text-slate-600">
                    <MapPin className="h-3.5 w-3.5 text-amber-700" />
                    {j.locality ? `${j.locality}, ` : ""}
                    {j.taluka || "Unknown taluka"} · Priority: {j.priority}
                  </p>
                  {j.work_deadline && (
                    <p className="inline-flex items-center gap-1 rounded-lg bg-amber-100/80 px-2.5 py-1 text-[11px] font-semibold text-amber-950">
                      <Clock className="h-3.5 w-3.5 text-amber-700" />
                      Deadline: {formatDeadline(j.work_deadline)}
                    </p>
                  )}
                  {citPhoto && (
                    <img
                      src={citPhoto.data_url}
                      alt="Citizen before photo"
                      className="max-h-36 rounded-xl object-cover ring-1 ring-amber-200"
                    />
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button
                      size="sm"
                      disabled={busyId === j.dispatch_id}
                      onClick={async () => {
                        setBusyId(j.dispatch_id);
                        try {
                          const r = await api.acceptDispatch(j.dispatch_id);
                          setToast({ kind: "success", text: r.message });
                          await loadPortal();
                        } finally {
                          setBusyId(null);
                        }
                      }}
                      className="h-9 rounded-xl bg-emerald-600 px-4 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      Accept Job
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busyId === j.dispatch_id}
                      onClick={async () => {
                        setBusyId(j.dispatch_id);
                        try {
                          const r = await api.timeoutDispatch(j.dispatch_id);
                          setToast({ kind: "success", text: r.message });
                          await loadPortal();
                        } finally {
                          setBusyId(null);
                        }
                      }}
                      className="h-9 rounded-xl border-amber-300 bg-white px-4 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                    >
                      Pass → Next Worker
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {/* Active Jobs (Upload Before/After Photo & Check AI Score) */}
      <div className="space-y-3">
        <h2 className="text-sm font-bold text-slate-800">My Active Jobs ({activeJobs.length})</h2>
        {activeJobs.length === 0 ? (
          <Card className="border-slate-200/70">
            <CardContent className="p-6 text-center text-xs text-slate-500">
              No active jobs right now. When your department dispatches a complaint to you, it appears here with a live accept timer.
            </CardContent>
          </Card>
        ) : (
          activeJobs.map((j) => {
            const citPhoto = beforePhotos[j.grievance_code];
            const ownBefore = pickedBefore[j.dispatch_id];
            const ownAfter = pickedAfter[j.dispatch_id];
            const hasBefore = Boolean(citPhoto || ownBefore);
            return (
              <Card key={j.dispatch_id} className="border-emerald-200 bg-white shadow-sm">
                <CardHeader className="pb-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="font-mono text-sm">{j.grievance_code}</CardTitle>
                    <Badge variant="success">On Site · Working</Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  <p className="text-sm font-semibold text-slate-900">{j.ai_summary}</p>
                  <p className="text-slate-600">{j.complaint_text}</p>
                  <p className="flex items-center gap-1 text-slate-500">
                    <MapPin className="h-3.5 w-3.5 text-teal-700" />
                    {j.locality ? `${j.locality}, ` : ""}
                    {j.taluka || "Unknown taluka"}
                  </p>
                  {j.work_deadline && (
                    <p className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-900 ring-1 ring-indigo-200/70">
                      <Clock className="h-3.5 w-3.5 text-indigo-700" />
                      Deadline: {formatDeadline(j.work_deadline)}
                    </p>
                  )}

                  {/* Capture Mode Toggle: Live Camera + GPS (default) vs File Upload (kept for demo/fallback) */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <span className="text-[11px] font-semibold text-slate-700">Proof Capture Method</span>
                    <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setCaptureMode((prev) => ({ ...prev, [j.dispatch_id]: "camera" }))}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-semibold transition-colors ${
                          (captureMode[j.dispatch_id] || "camera") === "camera"
                            ? "bg-emerald-700 text-white shadow-sm"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        <Video className="h-3 w-3" />
                        Live Camera + GPS
                      </button>
                      <button
                        type="button"
                        onClick={() => setCaptureMode((prev) => ({ ...prev, [j.dispatch_id]: "file" }))}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-semibold transition-colors ${
                          (captureMode[j.dispatch_id] || "camera") === "file"
                            ? "bg-white text-slate-900 shadow-sm"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        <Upload className="h-3 w-3" />
                        File Upload
                      </button>
                    </div>
                  </div>

                  {/* Before & After Photo Capture / Upload */}
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/70 p-3 text-center">
                      <p className="mb-1.5 font-semibold text-slate-700">Before Photo</p>
                      {citPhoto && !ownBefore ? (
                        <div className="space-y-1">
                          <img
                            src={citPhoto.data_url}
                            alt="Citizen before photo"
                            className="mx-auto max-h-32 rounded-lg object-cover ring-1 ring-emerald-300"
                          />
                          <p className="text-[10px] font-medium text-emerald-700">
                            ✓ Provided by citizen — no re-upload needed (compared with your After photo)
                          </p>
                        </div>
                      ) : ownBefore ? (
                        <div className="space-y-1">
                          <img
                            src={ownBefore.dataUrl}
                            alt="Worker before photo"
                            className="mx-auto max-h-32 rounded-lg object-cover ring-1 ring-indigo-300"
                          />
                          <p className="text-[10px] font-medium text-teal-800">
                            {ownBefore.source === "live_camera"
                              ? ownBefore.gps
                                ? `Live Camera · ${ownBefore.gps.lat.toFixed(4)}, ${ownBefore.gps.lon.toFixed(4)}`
                                : "Live Camera"
                              : "File upload"}
                          </p>
                        </div>
                      ) : (captureMode[j.dispatch_id] || "camera") === "camera" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            void openLiveCamera({
                              dispatchId: j.dispatch_id,
                              grievanceCode: j.grievance_code,
                              slot: "before",
                            })
                          }
                          className="h-8 rounded-lg border-teal-300 bg-white text-[11px] font-semibold text-teal-900 hover:bg-teal-50"
                        >
                          <Video className="h-3.5 w-3.5" />
                          Take Live Before Photo
                        </Button>
                      ) : (
                        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 ring-1 ring-slate-200 hover:bg-slate-100">
                          <Camera className="h-3.5 w-3.5" />
                          Upload Before Photo
                          <input
                            type="file"
                            accept="image/*"
                            className="sr-only"
                            onChange={async (e) => {
                              const f = e.target.files?.[0];
                              if (!f) return;
                              const c = await compressImage(f);
                              setPickedBefore((prev) => ({
                                ...prev,
                                [j.dispatch_id]: { ...c, source: "file_upload" },
                              }));
                            }}
                          />
                        </label>
                      )}
                    </div>

                    <div className="rounded-xl border border-dashed border-emerald-400 bg-emerald-50/40 p-3 text-center">
                      <p className="mb-1.5 font-semibold text-emerald-900">After Photo (Proof of Work)</p>
                      {ownAfter && (
                        <div className="mb-2 space-y-1">
                          <img
                            src={ownAfter.dataUrl}
                            alt="Worker after photo"
                            className="mx-auto max-h-32 rounded-lg object-cover ring-1 ring-emerald-300"
                          />
                          <p className="text-[10px] font-medium text-emerald-800">
                            {ownAfter.source === "live_camera"
                              ? ownAfter.gps
                                ? `Live Camera · ${ownAfter.gps.lat.toFixed(4)}, ${ownAfter.gps.lon.toFixed(4)}`
                                : "Live Camera"
                              : "File upload"}
                          </p>
                        </div>
                      )}
                      {(captureMode[j.dispatch_id] || "camera") === "camera" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            void openLiveCamera({
                              dispatchId: j.dispatch_id,
                              grievanceCode: j.grievance_code,
                              slot: "after",
                            })
                          }
                          className="h-8 rounded-lg border-emerald-400 bg-white text-[11px] font-semibold text-emerald-900 hover:bg-emerald-50"
                        >
                          <Video className="h-3.5 w-3.5" />
                          {ownAfter ? "Retake Live After Photo" : "Take Live After Photo"}
                        </Button>
                      ) : (
                        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-[11px] font-semibold text-emerald-800 ring-1 ring-emerald-300 hover:bg-emerald-50">
                          <Camera className="h-3.5 w-3.5" />
                          {ownAfter ? "Change After Photo" : "Upload After Photo"}
                          <input
                            type="file"
                            accept="image/*"
                            className="sr-only"
                            onChange={async (e) => {
                              const f = e.target.files?.[0];
                              if (!f) return;
                              const c = await compressImage(f);
                              setPickedAfter((prev) => ({
                                ...prev,
                                [j.dispatch_id]: { ...c, source: "file_upload" },
                              }));
                            }}
                          />
                        </label>
                      )}
                    </div>
                  </div>

                  {/* Worker Resolution Note / Work Description */}
                  <div className="space-y-1">
                    <label className="text-[11px] font-semibold text-slate-700">
                      Work Description / Note (what you fixed)
                    </label>
                    <textarea
                      rows={2}
                      value={workNotes[j.dispatch_id] || ""}
                      onChange={(e) =>
                        setWorkNotes((prev) => ({ ...prev, [j.dispatch_id]: e.target.value }))
                      }
                      placeholder="e.g. Cleared garbage pile, sanitized roadside area, and disposed at dumping yard."
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-900 focus:border-emerald-600 focus:bg-white focus:outline-none"
                    />
                  </div>

                  <div className="flex flex-wrap justify-end gap-2 pt-1">
                    <Button
                      size="sm"
                      disabled={busyId === j.dispatch_id || !hasBefore || !ownAfter}
                      onClick={async () => {
                        if (!ownAfter) return;
                        setBusyId(j.dispatch_id);
                        try {
                          const bUrl = ownBefore ? ownBefore.dataUrl : citPhoto!.data_url;
                          const bName = ownBefore ? ownBefore.name : citPhoto!.filename;
                          await api.verifyRepair(j.grievance_code, {
                            before_image_b64: bUrl,
                            after_image_b64: ownAfter.dataUrl,
                            before_filename: bName,
                            after_filename: ownAfter.name,
                            before_gps: ownBefore?.gps ? { lat: ownBefore.gps.lat, lon: ownBefore.gps.lon } : null,
                            after_gps: ownAfter.gps ? { lat: ownAfter.gps.lat, lon: ownAfter.gps.lon } : null,
                            before_taken_at: ownBefore?.takenAt || null,
                            after_taken_at: ownAfter.takenAt || null,
                          });
                          await api.completeDispatch(j.dispatch_id, workNotes[j.dispatch_id]?.trim() || undefined);
                          setToast({
                            kind: "success",
                            text: "Proof submitted! AI checked your photos & marked your job complete.",
                          });
                          await loadPortal();
                        } catch (err) {
                          setToast({
                            kind: "error",
                            text: err instanceof Error ? err.message : "Could not submit proof.",
                          });
                        } finally {
                          setBusyId(null);
                        }
                      }}
                      className="h-9 rounded-xl bg-emerald-700 px-4 text-xs font-semibold text-white hover:bg-emerald-800"
                    >
                      {busyId === j.dispatch_id ? "Checking AI Score..." : "Submit Proof & Check AI Score"}
                    </Button>
                  </div>
                  <p className="text-[11px] text-slate-400">
                    AI checks photo authenticity immediately; your Department Officer reviews & approves final closure.
                  </p>
                </CardContent>
              </Card>
            );
          })
        )}
      </div>

      {/* Completed Jobs + AI Verification Verdict */}
      {doneJobs.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-sm font-bold text-slate-800">Completed Jobs ({doneJobs.length})</h2>
          {doneJobs.map((j) => (
            <Card key={j.dispatch_id} className="border-slate-200/80 bg-white shadow-sm">
              <CardContent className="space-y-2 p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-bold text-slate-900">{j.grievance_code}</span>
                  {j.verification ? (
                    <Badge
                      variant={
                        j.verification.verdict === "SUSPICIOUS_HUMAN_REVIEW"
                          ? "destructive"
                          : j.verification.verdict === "NEEDS_MORE_EVIDENCE"
                          ? "warning"
                          : "success"
                      }
                    >
                      AI Check:{" "}
                      {j.verification.verdict === "SUSPICIOUS_HUMAN_REVIEW"
                        ? "Suspicious"
                        : j.verification.verdict === "NEEDS_MORE_EVIDENCE"
                        ? "Uncertain"
                        : "Matched"}
                    </Badge>
                  ) : (
                    <Badge variant="neutral">No photos</Badge>
                  )}
                </div>
                <p className="font-medium text-slate-800">{j.ai_summary}</p>
                {j.verification && (
                  <div className="space-y-0.5 rounded-xl bg-slate-50 p-3 text-[11px] text-slate-700">
                    {j.verification.matched.map((m, i) => (
                      <p key={`m-${i}`} className="text-emerald-800">✓ {m}</p>
                    ))}
                    {j.verification.suspicious.map((s, i) => (
                      <p key={`s-${i}`} className="flex items-start gap-1 text-red-700">
                        <ShieldAlert className="mt-0.5 h-3 w-3 shrink-0" />
                        {s}
                      </p>
                    ))}
                    {j.verification.uncertain.map((u, i) => (
                      <p key={`u-${i}`} className="text-amber-800">? {u}</p>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Live Camera + GPS Capture Modal (no gallery/file picker) */}
      {cameraTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-3 rounded-2xl bg-white p-4 shadow-2xl">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Live Camera — {cameraTarget.slot === "before" ? "Before Photo" : "After Photo"}
                </h3>
                <p className="font-mono text-[11px] text-slate-500">{cameraTarget.grievanceCode}</p>
              </div>
              <button
                type="button"
                onClick={stopCamera}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
                aria-label="Close camera"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 text-[11px]">
              <span className="inline-flex items-center gap-1.5 font-semibold text-slate-700">
                <MapPin className="h-3.5 w-3.5 text-teal-700" />
                Live GPS
              </span>
              {gpsStatus === "locked" && liveGps ? (
                <span className="font-mono font-semibold text-emerald-700">
                  {liveGps.lat.toFixed(5)}, {liveGps.lon.toFixed(5)}
                  {liveGps.accuracy ? ` (±${liveGps.accuracy}m)` : ""}
                </span>
              ) : gpsStatus === "locating" ? (
                <span className="text-amber-700">Getting GPS location...</span>
              ) : (
                <div className="flex items-center gap-2">
                  <span className="text-amber-700">{gpsError || "GPS unavailable"}</span>
                  <button
                    type="button"
                    onClick={acquireGps}
                    className="rounded-md bg-white px-2 py-0.5 font-semibold text-teal-800 ring-1 ring-teal-300 hover:bg-teal-50"
                  >
                    Retry GPS
                  </button>
                </div>
              )}
            </div>

            {cameraError ? (
              <div className="rounded-xl bg-red-50 p-4 text-center text-xs text-red-800">{cameraError}</div>
            ) : (
              <div className="overflow-hidden rounded-xl bg-slate-900">
                <video
                  ref={videoRef}
                  playsInline
                  muted
                  autoPlay
                  className="aspect-[4/3] w-full object-cover"
                />
              </div>
            )}

            <div className="flex items-center justify-end gap-2">
              <Button size="sm" variant="outline" onClick={stopCamera} className="h-9 rounded-xl text-xs">
                Cancel
              </Button>
              <Button
                size="sm"
                disabled={Boolean(cameraError)}
                onClick={snapLivePhoto}
                className="h-9 rounded-xl bg-emerald-700 px-4 text-xs font-semibold text-white hover:bg-emerald-800"
              >
                <Camera className="h-4 w-4" />
                Capture Live Photo
              </Button>
            </div>
          </div>
        </div>
      )}

      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
