/** Placing an uploaded video on the map as a camera (the next map click after "Place on map"). */
import { useStore } from "../store";
import { ops } from "./api";
import { useOps } from "./store";

export async function placeVideoCameraAt(lon: number, lat: number): Promise<void> {
  const st = useStore.getState();
  const vid = useOps.getState().placeVideo;
  if (!st.site || !vid) return;
  useOps.getState().set({ placeVideo: null });
  try {
    const r = await ops.placeVideoCamera(st.site.id, vid, { lon, lat });
    await st.reloadFeatures();
    st.toast(
      "success",
      `Camera ${r.camera_id} placed${r.road ? ` on ${r.road}` : ""}: counts from your video, ground area ${Math.round(r.counted_area_m2)} m² (${r.counted_area_source}). Adjust bearing / height in the inspector if needed.`,
    );
    useOps.getState().refresh();
  } catch (e) {
    st.fail(e, "Placing the video camera");
  }
}
