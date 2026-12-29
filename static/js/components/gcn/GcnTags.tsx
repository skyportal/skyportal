import { useState } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import { alpha } from "@mui/material/styles";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetProfileQuery } from "../../ducks/profile";
import { useDeleteGcnTagMutation } from "../../ducks/gcnTags";
import { useGetConfigQuery } from "../../ducks/config";
import AddGcnTag from "./AddGcnTag";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import RemovableChip from "../RemovableChip";
import { getContrastColor } from "../ObjectTags";

const aliasId = (aliases: string[] | undefined, prefix: string) =>
  aliases?.find((alias) => alias.startsWith(`${prefix}#`))?.split("#")[1];

const AREA_TAG = /^< (\d+) sq\. deg\.$/;

// Area tags are cumulative ("< 200" implies "< 500"); show only the tightest.
export const localizationTagTexts = (
  localizations: { localization_name?: string; tags?: any[] }[] | undefined,
): string[] => {
  // Localizations come newest first; a GW event can also hold those of coincident events.
  const gwMap = localizations?.find((loc) =>
    loc.localization_name?.includes(".multiorder.fits"),
  );
  const tags = [
    ...new Set(
      (gwMap ? [gwMap] : localizations)?.flatMap(
        (loc) => loc.tags?.map((tag: any) => tag.text as string) ?? [],
      ),
    ),
  ];
  const areas = tags.map((tag) => AREA_TAG.exec(tag)?.[1]).filter(Boolean);
  const tightest = Math.min(...areas.map(Number));
  return tags.filter((tag) => {
    const area = AREA_TAG.exec(tag)?.[1];
    return !area || Number(area) === tightest;
  });
};

interface GcnTagsProps {
  gcnEvent: {
    dateobs: string;
    tags?: string[];
    aliases?: string[];
    localizations?: { id?: number; localization_name?: string; tags?: any[] }[];
    [key: string]: any;
  };
  addTags?: boolean;
}

const GcnTags = ({ gcnEvent, addTags = true }: GcnTagsProps) => {
  const dispatch = useAppDispatch();
  const [deleteGcnTag] = useDeleteGcnTagMutation();
  const { data: userProfile } = useGetProfileQuery();
  const tagColors = (useGetConfigQuery().data as any)?.gcnTagsClasses ?? {};
  const [tagToDelete, setTagToDelete] = useState<string | null>(null);

  const permission =
    userProfile?.permissions.includes("System admin") ||
    userProfile?.permissions.includes("Manage GCNs");

  const graceid = aliasId(gcnEvent.aliases, "IGWN");
  const fermiid = aliasId(gcnEvent.aliases, "FERMI");
  const links: Record<string, string | undefined> = {
    LVC: graceid && `https://gracedb.ligo.org/superevents/${graceid}/view/`,
    Fermi:
      fermiid &&
      `http://heasarc.gsfc.nasa.gov/FTP/fermi/data/gbm/triggers/${gcnEvent.dateobs.slice(0, 4)}/${fermiid}/quicklook/`,
  };
  const localizationTags = localizationTagTexts(gcnEvent.localizations);

  const deleteTag = () =>
    deleteGcnTag({ gcnEventID: gcnEvent.dateobs, tag: tagToDelete! })
      .unwrap()
      .then(() => {
        dispatch(showNotification("GCN Event Tag deleted"));
        setTagToDelete(null);
      })
      .catch(() => {
        // error notification handled centrally by the base query
      });

  return (
    <Box
      sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 0.5 }}
      {...({ name: "gcn_triggers-tags" } as any)}
    >
      {[...new Set(gcnEvent.tags ?? [])].map((tag) => (
        <RemovableChip
          key={tag}
          size="small"
          label={tag}
          {...(links[tag] && {
            component: "a",
            href: links[tag],
            target: "_blank",
            clickable: true,
          })}
          sx={(theme) => ({
            backgroundColor:
              tagColors[tag] ?? alpha(theme.palette.text.primary, 0.08),
            ...(tagColors[tag] && { color: getContrastColor(tagColors[tag]) }),
          })}
          {...(permission && {
            onDelete: (event: any) => {
              event.preventDefault();
              setTagToDelete(tag);
            },
          })}
        />
      ))}
      {localizationTags.map((tag) => (
        <Chip
          key={tag}
          size="small"
          variant="outlined"
          label={tag}
          sx={{ borderColor: tagColors[tag] }}
        />
      ))}
      {addTags && permission && <AddGcnTag gcnEvent={gcnEvent as any} />}
      <ConfirmDeletionDialog
        deleteFunction={deleteTag}
        dialogOpen={tagToDelete !== null}
        closeDialog={() => setTagToDelete(null)}
        resourceName="tag"
      />
    </Box>
  );
};

export default GcnTags;
