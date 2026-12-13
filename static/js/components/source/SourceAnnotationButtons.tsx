import { useState } from "react";

import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Button from "../Button";
import softButtonsSx from "../softButtons";

import SourceAnnotationButtonPlugins from "./SourceAnnotationButtonPlugins";

import {
  useFetchAlmaMutation,
  useFetchGaiaMutation,
  useFetchWiseMutation,
  useFetchVizierMutation,
  useFetchDatalabMutation,
  useFetchPS1Mutation,
  useFetchSpherexMutation,
} from "../../ducks/source";
import type { Source } from "../../types";

interface SourceAnnotationButtonsProps {
  source: Source;
}

const SourceAnnotationButtons = ({ source }: SourceAnnotationButtonsProps) => {
  const [fetchGaia] = useFetchGaiaMutation();
  const [fetchWise] = useFetchWiseMutation();
  const [fetchVizier] = useFetchVizierMutation();
  const [fetchDatalab] = useFetchDatalabMutation();
  const [fetchPS1] = useFetchPS1Mutation();
  const [fetchAlma] = useFetchAlmaMutation();
  const [fetchSpherex] = useFetchSpherexMutation();

  const [isSubmittingAnnotationGaia, setIsSubmittingAnnotationGaia] =
    useState<any>(null);
  const handleAnnotationGaia = async (id: string) => {
    setIsSubmittingAnnotationGaia(id);
    await fetchGaia(id);
    setIsSubmittingAnnotationGaia(null);
  };

  const [isSubmittingAnnotationWise, setIsSubmittingAnnotationWise] =
    useState<any>(null);
  const handleAnnotationWise = async (id: string) => {
    setIsSubmittingAnnotationWise(id);
    await fetchWise(id);
    setIsSubmittingAnnotationWise(null);
  };

  const [isSubmittingAnnotationQuasar, setIsSubmittingAnnotationQuasar] =
    useState<any>(null);
  const handleAnnotationQuasar = async (id: string) => {
    setIsSubmittingAnnotationQuasar(id);
    await fetchVizier({ sourceID: id, catalog: "VII/290" });
    setIsSubmittingAnnotationQuasar(null);
  };

  const [isSubmittingAnnotationGalex, setIsSubmittingAnnotationGalex] =
    useState<any>(null);
  const handleAnnotationGalex = async (id: string) => {
    setIsSubmittingAnnotationGalex(id);
    await fetchVizier({ sourceID: id, catalog: "II/335/galex_ais" });
    setIsSubmittingAnnotationGalex(null);
  };

  const [isSubmittingAnnotationPhotoz, setIsSubmittingAnnotationPhotoz] =
    useState<any>(null);
  const handleAnnotationPhotoz = async (id: string) => {
    setIsSubmittingAnnotationPhotoz(id);
    await fetchDatalab({ sourceID: id, catalog: "ls_dr10" });
    setIsSubmittingAnnotationPhotoz(null);
  };

  const [
    isSubmittingAnnotationPhotozDesi,
    setIsSubmittingAnnotationPhotozDesi,
  ] = useState<any>(null);
  const handleAnnotationDesi = async (id: string) => {
    setIsSubmittingAnnotationPhotozDesi(id);
    await fetchDatalab({ sourceID: id, catalog: "desi_dr1" });
    setIsSubmittingAnnotationPhotozDesi(null);
  };

  const [isSubmittingAnnotationPS1, setIsSubmittingAnnotationPS1] =
    useState<any>(null);
  const handleAnnotationPS1 = async (id: string) => {
    setIsSubmittingAnnotationPS1(id);
    await fetchPS1(id);
    setIsSubmittingAnnotationPS1(null);
  };

  const [isSubmittingAnnotationAlma, setIsSubmittingAnnotationAlma] =
    useState<any>(null);
  const handleAnnotationAlma = async (id: string) => {
    setIsSubmittingAnnotationAlma(id);
    await fetchAlma(id);
    setIsSubmittingAnnotationAlma(null);
  };

  const [isSubmittingAnnotationSpherex, setIsSubmittingAnnotationSpherex] =
    useState<any>(null);
  const handleAnnotationSpherex = async (id: string) => {
    setIsSubmittingAnnotationSpherex(id);
    await fetchSpherex(id);
    setIsSubmittingAnnotationSpherex(null);
  };

  return (
    <Box
      sx={(theme) => ({
        ...softButtonsSx(theme),
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(104px, 1fr))",
        gap: 0.75,
        "& .MuiButton-sizeSmall": {
          width: "100%",
          minWidth: 0,
          py: 0.25,
          px: 0.5,
          fontSize: "0.8rem",
          whiteSpace: "nowrap",
        },
        "& > div": {
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
        },
      })}
    >
      {isSubmittingAnnotationGaia === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationGaia(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`gaiaRequest_${source.id}`}
        >
          Gaia
        </Button>
      )}
      {isSubmittingAnnotationWise === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationWise(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`wiseRequest_${source.id}`}
        >
          WISE Colors
        </Button>
      )}
      {isSubmittingAnnotationQuasar === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationQuasar(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`quasarRequest_${source.id}`}
        >
          Million Quasar
        </Button>
      )}
      {isSubmittingAnnotationGalex === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationGalex(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`galexRequest_${source.id}`}
        >
          GALEX
        </Button>
      )}
      {isSubmittingAnnotationPhotoz === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationPhotoz(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`photozRequest_${source.id}`}
        >
          Photoz LS DR10
        </Button>
      )}
      {isSubmittingAnnotationPhotozDesi === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationDesi(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`photozDesiRequest_${source.id}`}
        >
          DESI DR1
        </Button>
      )}
      {isSubmittingAnnotationPS1 === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationPS1(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`ps1Request_${source.id}`}
        >
          PS1
        </Button>
      )}
      {isSubmittingAnnotationAlma === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationAlma(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`almaRequest_${source.id}`}
        >
          ALMA
        </Button>
      )}
      {isSubmittingAnnotationSpherex === source.id ? (
        <div>
          <CircularProgress size={20} />
        </div>
      ) : (
        <Button
          secondary
          onClick={() => {
            handleAnnotationSpherex(source.id);
          }}
          size="small"
          type="submit"
          data-testid={`spherexRequest_${source.id}`}
        >
          SPHEREx
        </Button>
      )}
      <SourceAnnotationButtonPlugins {...({ source } as any)} />
    </Box>
  );
};

export default SourceAnnotationButtons;
