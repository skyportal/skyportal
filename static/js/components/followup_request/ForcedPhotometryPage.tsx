import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import {
  useGetInstrumentFormsQuery,
  useGetInstrumentsQuery,
} from "../../ducks/instruments";
import FollowupRequestForm from "./FollowupRequestForm";

const parsePosition = (ra: string, dec: string) => {
  if (!ra.trim() || !dec.trim()) return null;
  const position = { ra: Number(ra), dec: Number(dec) };
  return position.ra >= 0 &&
    position.ra < 360 &&
    position.dec >= -90 &&
    position.dec <= 90
    ? position
    : null;
};

const ForcedPhotometryPage = () => {
  const [params] = useSearchParams();
  const [ra, setRa] = useState(params.get("ra") ?? "");
  const [dec, setDec] = useState(params.get("dec") ?? "");
  const [position, setPosition] = useState(() => parsePosition(ra, dec));
  const [submitted, setSubmitted] = useState<{ objId: string; id: number }>();
  const { data: instruments, isLoading: loadingInstruments } =
    useGetInstrumentsQuery();
  const { data: forms, isLoading: loadingForms } = useGetInstrumentFormsQuery();
  const validPosition = parsePosition(ra, dec);

  return (
    <Box sx={{ maxWidth: 720, mx: "auto", p: 2 }}>
      <Typography variant="h5" component="h1">
        Forced Photometry
      </Typography>
      <Box
        component="form"
        onSubmit={(event) => {
          event.preventDefault();
          setPosition(validPosition);
          setSubmitted(undefined);
        }}
        sx={{ display: "flex", flexWrap: "wrap", gap: 2, my: 2 }}
      >
        <TextField
          label="RA (degrees)"
          value={ra}
          onChange={(event) => {
            setRa(event.target.value);
            setPosition(null);
            setSubmitted(undefined);
          }}
        />
        <TextField
          label="Dec (degrees)"
          value={dec}
          onChange={(event) => {
            setDec(event.target.value);
            setPosition(null);
            setSubmitted(undefined);
          }}
        />
        <Button type="submit" disabled={!validPosition}>
          Use position
        </Button>
      </Box>
      {submitted && (
        <Alert severity="info">
          <Link
            to={`/source/${encodeURIComponent(submitted.objId)}#forced-photometry-header`}
          >
            View request {submitted.id} and results
          </Link>
        </Alert>
      )}
      {position && (
        <>
          <Typography variant="body2">
            SkyPortal stores this coordinate target in your personal group. Use
            the request form to choose who receives the photometry.
          </Typography>
          {loadingInstruments || loadingForms ? (
            <CircularProgress size={22} />
          ) : instruments && forms ? (
            <FollowupRequestForm
              position={position}
              requestType="forced_photometry"
              instrumentList={instruments}
              instrumentFormParams={forms}
              onSubmitted={(objId, id) => setSubmitted({ objId, id })}
            />
          ) : (
            <Alert severity="error">Could not load the instrument forms.</Alert>
          )}
        </>
      )}
    </Box>
  );
};

export default ForcedPhotometryPage;
