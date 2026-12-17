import { lazy, Suspense, type ComponentProps } from "react";
import type MapViewType from "./MapView";

const MapView = lazy(() => import("./MapView"));

/** Map loaded on demand so the first screen paints before the map library arrives. */
export default function Map(props: ComponentProps<typeof MapViewType>) {
  return (
    <Suspense fallback={<div className="map skel" style={{ borderRadius: 0 }} aria-label={props.label} role="img" />}>
      <MapView {...props} />
    </Suspense>
  );
}
