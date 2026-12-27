import { Children } from "react";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import { makeStyles } from "tss-react/mui";
import { alpha } from "@mui/material/styles";

import { useFetchSourcePhotometryQuery } from "../../ducks/photometry";
import { dec_to_dms, ra_to_hours } from "../../units";
import { sbdbUrl } from "../moving_object/KnownObjectChip";

dayjs.extend(utc);

const useStyles = makeStyles()((theme) => ({
  SurveyLinkList: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(80px, 1fr))",
    gap: "6px",
  },
  SurveyLink: {
    display: "block",
    padding: "2px 4px",
    borderRadius: "8px",
    backgroundColor: alpha(theme.palette.text.primary, 0.06),
    color: theme.palette.text.primary,
    fontSize: "0.8rem",
    fontWeight: 500,
    lineHeight: 1.75,
    letterSpacing: theme.typography.button.letterSpacing,
    textAlign: "center",
    whiteSpace: "nowrap",
    "&:hover": {
      backgroundColor: alpha(theme.palette.text.primary, 0.11),
    },
  },
  submitButton: {
    border: "none",
    background: "none",
    cursor: "pointer",
    padding: 0,
    margin: 0,
    width: "100%",
    font: "inherit",
    color: "inherit",
  },
}));

interface SurveyLinkProps {
  name: string;
  url?: string | null;
}

const SurveyLink = ({ name, url = null }: SurveyLinkProps) => {
  const { classes: styles } = useStyles();
  return (
    <a href={url || undefined} target="_blank" rel="noreferrer">
      <span className={styles.SurveyLink}>{name}</span>
    </a>
  );
};

interface SurveyLinkFormProps {
  name: string;
  url: string;
  formData: Record<string, any>;
  urlEncoded?: boolean;
}

const SurveyLinkForm = ({
  name,
  url,
  formData,
  urlEncoded = false,
}: SurveyLinkFormProps) => {
  const { classes: styles } = useStyles();
  return (
    <div className={styles.SurveyLink}>
      <form
        method="post"
        target="_blank"
        rel="noreferrer"
        action={url}
        encType={
          urlEncoded
            ? "application/x-www-form-urlencoded"
            : "multipart/form-data"
        }
      >
        {Object.entries(formData).map(([key, value]) => (
          <input type="hidden" key={key} name={key} value={value} />
        ))}
        <button type="submit" className={styles.submitButton}>
          {name}
        </button>
      </form>
    </div>
  );
};

export const nedConeSearchUrl = (ra: number, dec: number) =>
  `https://ned.ipac.caltech.edu/conesearch?search_type=Near%20Position%20Search&in_csys=Equatorial&in_equinox=J2000&ra=${ra}d&dec=${dec}d&radius=1.0&Z_CONSTRAINT=Unconstrained`;

// Position searches in static-sky catalogs say nothing about a moving object.
const SOLAR_SYSTEM_LINKS = ["Aladin", "Legacy", "MPChecker", "ZTF"];

interface SurveyLinkListProps {
  ra: number;
  dec: number;
  id: string;
  solarSystem?: boolean;
  mpcName?: string | null;
}

const SurveyLinkList = ({
  ra,
  dec,
  id,
  solarSystem = false,
  mpcName,
}: SurveyLinkListProps) => {
  const { classes: styles } = useStyles();
  const ra_hrs = ra_to_hours(ra, ":");
  const dec_hrs = dec_to_dms(dec, ":");
  // TODO: const thumbnail_timestamp = "TODO";
  const { data: objPhotometry } = useFetchSourcePhotometryQuery({ id });

  let isDetected = false;
  let magErr = Infinity;
  let timeStamp: any = null;

  if (objPhotometry) {
    objPhotometry.forEach((phot: any) => {
      if (phot.mag) {
        isDetected = true;
        if (phot.magerr < magErr) {
          magErr = phot.magerr;

          // convert MJD to unix timestamp in ms
          timeStamp = dayjs.unix((phot.mjd - 40587) * 86400.0).utc();
        }
      }
    });
  }

  // ACROSS visibility calculator: default to a 7-day window starting now
  const acrossBegin = dayjs.utc().format("YYYY-MM-DDTHH:mm:ss");
  const acrossEnd = dayjs.utc().add(7, "day").format("YYYY-MM-DDTHH:mm:ss");

  const links = (
    <>
      <SurveyLink
        name="ACROSS"
        url={`https://science.data.nasa.gov/across/app/visibility-calculator?ra=${ra}&dec=${dec}&date_range_begin=${encodeURIComponent(
          acrossBegin,
        )}&date_range_end=${encodeURIComponent(acrossEnd)}`}
      />
      <SurveyLink
        name="ADS"
        url={`https://ui.adsabs.harvard.edu/search/q=object%22${ra}%20${
          dec > 0 ? "%2B" : ""
        }${dec}%3A0%201%22&sort=date%20desc%2C%20bibcode%20desc&p_=0`}
      />
      <SurveyLink
        name="Aladin"
        url={`http://aladin.unistra.fr/AladinLite/?target=${ra_to_hours(
          ra,
          "%20",
        )}${dec > 0 ? "%2B" : ""}${dec_to_dms(
          dec,
          "%20",
          false,
        )}&fov=0.08&survey=P%2FPanSTARRS%2FDR1%2Fcolor-z-zg-g`}
      />
      <SurveyLink
        name="CFHT"
        url={`https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/search/?Observation.collection=CFHT&Plane.position.bounds@Shape1Resolver.value=ALL&Plane.position.bounds=${ra}%20${dec}#resultTableTab`}
      />
      <SurveyLink
        name="DSS2"
        url={`https://archive.stsci.edu/cgi-bin/dss_search?v=poss2ukstu_red&r=${ra}&d=${dec}&e=J2000&h=15.0&w=15.0&f=gif&c=none&fov=NONE&v3=`}
      />
      <SurveyLink
        name="ESO"
        url={`https://archive.eso.org/wdb/wdb/eso/eso_archive_main/query?ra=${ra_hrs}&dec=${dec_hrs}&deg_or_hour=hours&box=00+10+00&max_rows_returned=500`}
      />
      <SurveyLink
        name="Extinction"
        url={`https://ned.ipac.caltech.edu/extinction_calculator?in_csys=Equatorial&in_equinox=J2000.0&obs_epoch=2000.0&ra=${ra_to_hours(
          ra,
          null,
        )}&dec=${dec_to_dms(dec, null)}`}
      />
      <SurveyLinkForm
        name="FIRST"
        url="https://sundog.stsci.edu/cgi-bin/firstcutout"
        formData={{
          RA: `${ra_to_hours(ra, " ")} ${dec_to_dms(dec, " ")}`,
          Equinox: "J2000",
          Text: "0",
        }}
      />
      <SurveyLink
        name="Gaia DR3"
        url={`https://vizier.cds.unistra.fr/viz-bin/VizieR?-source=I/355/gaiadr3&-out.add=_r&-out.add=2C_DEJ&-sort=_r&-to=&-out.max=20&-meta.ucd=2&-meta.foot=1&-c=${ra_hrs}+${dec_hrs}&-c.rs=10`}
      />
      <SurveyLink
        name="Galex"
        url={`http://galex.stsci.edu/GR6/?page=searchresults&type=mastform&ra=${ra}&dec=${dec}&radius=1.0&outputformat=HTML_Table&max_records=20&action=Search`}
      />
      <SurveyLink
        name="HEASARC"
        url={`https://heasarc.gsfc.nasa.gov/cgi-bin/vo/datascope/jds.pl?position=${encodeURIComponent(
          ra_to_hours(ra, " "),
        )}%2C${encodeURIComponent(dec_to_dms(dec, " "))}&size=0.25`}
      />
      <SurveyLink
        name="Legacy"
        url={`https://www.legacysurvey.org/viewer?ra=${ra}&dec=${dec}&layer=ls-dr10&zoom=16&mark=${ra},${dec}`}
      />
      {isDetected && (
        <SurveyLinkForm
          name="MPChecker"
          url="https://minorplanetcenter.net/cgi-bin/mpcheck.cgi"
          formData={{
            year: timeStamp.format("YYYY"),
            month: timeStamp.format("MM"),
            day: `${timeStamp.format("DD")}.${Math.floor(
              (parseInt(timeStamp.format("H"), 10) / 24) * 10,
            )}`,
            which: "pos",
            ra: ra_to_hours(ra, " "),
            decl: dec_to_dms(dec, " "),
            TextArea: undefined,
            radius: "5",
            limit: "24.0",
            oc: "500",
            sort: "d",
            mot: "h",
            tmot: "s",
            pdes: "u",
            needed: "f",
            ps: "n",
            type: "p",
          }}
          urlEncoded
        />
      )}
      <SurveyLink name="NED" url={nedConeSearchUrl(ra, dec)} />
      <SurveyLink
        name="PTF"
        url={`https://irsa.ipac.caltech.edu/applications/ptf/#id=Hydra_ptf_ptf_image_pos&RequestClass=ServerRequest&DoSearch=true&intersect=CENTER&size=0.0083333334&subsize=0.13888889000000001&mcenter=all&dpLevel=l1&UserTargetWorldPt=${ra};${dec};EQ_J2000&SimpleTargetPanel.field.resolvedBy=nedthensimbad&ptfField=&ccdId=&projectId=ptf&searchName=ptf_image_pos&shortDesc=Search%20by%20Position&isBookmarkAble=true&isDrillDownRoot=true&isSearchResult=true`}
      />
      <SurveyLink
        name="SDSS"
        url={`https://skyserver.sdss.org/dr18/VisualTools/navi?opt=G&ra=${ra}&dec=${dec}&scale=0.1`}
      />
      <SurveyLink
        name="SIMBAD"
        url={`https://simbad.cds.unistra.fr/simbad/sim-coo?protocol=html&NbIdent=us=30&Radius.unit=arcsec&CooFrame=FK5&CooEpoch=2000&CooEqui=2000&Coord=${ra}d+${dec}d`}
      />
      <SurveyLink
        name="SNAD"
        url={`https://ztf.snad.space/search/${ra}%20${dec}/2`}
      />
      <SurveyLink
        name="SPHEREx"
        url={`https://irsa.ipac.caltech.edu/SIA?COLLECTION=spherex_dr1&COLLECTION=spherex_dr1_deep&COLLECTION=spherex_qr3&COLLECTION=spherex_qr3_deep&POS=circle+${ra}+${dec}+0.0003&RESPONSEFORMAT=HTML`}
      />
      <SurveyLink
        name="TNS"
        url={`https://www.wis-tns.org/search?&ra=${ra}&decl=${dec}&radius=10&coords_unit=arcsec`}
      />
      <SurveyLink
        name="VizieR"
        url={`https://vizier.cds.unistra.fr/viz-bin/VizieR?-source=&-out.add=_r&-out.add=2C_DEJ&-sort=_r&-to=&-out.max=20&-meta.ucd=2&-meta.foot=1&-c=${ra_hrs}+${dec_hrs}&-c.rs=10`}
      />
      <SurveyLink
        name="WISE"
        url={`https://irsa.ipac.caltech.edu/ibe/search/wise/allwise/p3am_cdd?POS=${ra},${dec}&ct=html`}
      />
      <SurveyLink
        name="ZTF"
        url={`https://irsa.ipac.caltech.edu/ibe/search/ztf/products/sci?POS=${ra},${dec}&ct=html&columns=obsdate,filtercode,field,ccdid,qid,maglimit`}
      />
    </>
  );

  return (
    <div className={styles.SurveyLinkList}>
      {solarSystem && mpcName && (
        <SurveyLink
          name="JPL"
          url={sbdbUrl(mpcName.match(/^\((\w+)\)/)?.[1] ?? mpcName)}
        />
      )}
      {solarSystem
        ? Children.toArray(links.props.children).filter((link: any) =>
            SOLAR_SYSTEM_LINKS.includes(link.props.name),
          )
        : links}
    </div>
  );
};

export default SurveyLinkList;
