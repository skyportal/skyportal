import WidgetSelect from "./WidgetSelect";

const TIMESPANS = [
  { label: "Day", sinceDaysAgo: "1" },
  { label: "Week", sinceDaysAgo: "7" },
  { label: "Month", sinceDaysAgo: "30" },
  { label: "6 months", sinceDaysAgo: "180" },
  { label: "Year", sinceDaysAgo: "365" },
];

interface TimespanSelectProps {
  value: string;
  onChange: (sinceDaysAgo: string) => void;
  testIdPrefix: string;
}

const TimespanSelect = ({
  value,
  onChange,
  testIdPrefix,
}: TimespanSelectProps) => (
  <WidgetSelect
    value={value}
    label={`${value} days`}
    options={TIMESPANS.map(({ label, sinceDaysAgo }) => ({
      value: sinceDaysAgo,
      label,
      testId: `${testIdPrefix}_${sinceDaysAgo}days`,
    }))}
    onChange={onChange}
    testId={`${testIdPrefix}_timespanButton`}
  />
);

export default TimespanSelect;
