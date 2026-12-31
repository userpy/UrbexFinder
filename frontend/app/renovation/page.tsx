import { Renovation } from "@/views/renovation";

export const metadata = {
  title: "Выселенки Москвы — UrbexFinder",
  description:
    "Карта домов программы реновации с подтверждёнными статусами расселения и источниками сведений.",
};

export default function Page() {
  return <Renovation />;
}
