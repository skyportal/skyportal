import { useEffect, useMemo } from "react";
import { shallowEqual } from "react-redux";

import { spectraApi } from "../../ducks/spectra";
import { useAppDispatch, useAppSelector } from "../../types/hooks";

const endpoint = spectraApi.endpoints.fetchSourceSpectra;

export default function useAssociatedSpectra(
  sourceId: string,
  associatedObjs?: { obj_id: string }[],
) {
  const dispatch = useAppDispatch();
  const sourceIds = useMemo(
    () =>
      [...new Set(associatedObjs?.map(({ obj_id }) => obj_id))].filter(
        (id) => id !== sourceId,
      ),
    [associatedObjs, sourceId],
  );
  const selectors = useMemo(
    () => sourceIds.map((id) => endpoint.select({ id })),
    [sourceIds],
  );

  useEffect(() => {
    const subscriptions = sourceIds.map((id) =>
      dispatch(endpoint.initiate({ id })),
    );
    return () => subscriptions.forEach((query) => query.unsubscribe());
  }, [dispatch, sourceIds]);

  const results = useAppSelector(
    (state) => selectors.map((select) => select(state)),
    shallowEqual,
  );
  return useMemo(
    () => ({
      spectra: results.flatMap(({ data }) => data ?? []),
      isLoading: results.some(
        ({ isUninitialized, isLoading, data }) =>
          isUninitialized || (isLoading && data === undefined),
      ),
      isError: results.some(({ isError }) => isError),
    }),
    [results],
  );
}
