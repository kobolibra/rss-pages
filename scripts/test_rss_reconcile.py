import io,json,tarfile,tempfile,unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from rss_reconcile import *
from rss_gate import decide, deployment
from rss_base import restore_tar
from rss_guard import inventory, assert_same

BASE="https://example.org/rss-pages"
URL="https://www.citadelsecurities.com/news-and-insights/macro-thoughts/test-note/"
PAR="A sufficiently detailed example covering this week's economic developments and the outlook for household spending. "
def fixture():
    return '<nav><h2>Search</h2></nav><div><h2>Example title | 18 December 2026</h2><p>'+PAR*4+'</p><ul><li>US: Example</li></ul><h3>Get the latest report</h3><p>CTA</p></div>'
class Reconcile(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.site=Path(self.tmp.name)
        for feed in FEEDS:
            page_for(self.site,BASE,feed,BASE+'/item/'+feed+'/prior/').parent.mkdir(parents=True)
            page_for(self.site,BASE,feed,BASE+'/item/'+feed+'/prior/').write_text("<h1>Prior</h1>"+PAR*9)
            (self.site/(feed+".xml")).write_text(f'<rss><channel><lastBuildDate>old</lastBuildDate><item><title>Prior</title><link>{BASE}/item/{feed}/prior/</link><guid>legacy-id</guid><pubDate>Thu, 17 Dec 2026 00:00:00 GMT</pubDate><description>Prior</description></item></channel></rss>')
    def tearDown(self):self.tmp.cleanup()
    def test_barclays_verified_and_idempotent(self):
        record=parse_barclays(fixture())
        self.assertEqual((record["title"],record["date"].date()),("Example title",date(2026,12,18)))
        self.assertNotIn("CTA",record["body"])
        with patch("rss_reconcile.get",return_value=fixture()):
            self.assertEqual(run_one(self.site,BASE,BARCLAYS)["state"],"updated")
            path=self.site/(BARCLAYS+".xml");before=path.read_bytes()
            self.assertEqual(run_one(self.site,BASE,BARCLAYS)["state"],"verified_unchanged")
            self.assertEqual(before,path.read_bytes())
            self.assertEqual(ET.parse(path).findall("./channel/item")[1].findtext("guid"),"legacy-id")
    def test_invalid_shape_and_stale_edition(self):
        for page in ["<h2>Search</h2>",fixture().replace(PAR*4,"short")]:
            with self.assertRaises(ValueError):parse_barclays(page)
        with self.assertRaises(ValueError):
            apply_records(self.site,BASE,BARCLAYS,load_base(self.site,BASE,BARCLAYS),[parse_barclays(fixture().replace("18 December","10 December"))])
    def test_denied_does_not_probe_again_or_claim_healthy(self):
        with patch("rss_reconcile.get",side_effect=requests.HTTPError("403")) as getter:
            res=run_one(self.site,BASE,CITADEL)
            self.assertEqual(getter.call_count,1)
            self.assertEqual(res["state"],"degraded");self.assertTrue(res["changed"])
            tree=load_base(self.site,BASE,CITADEL)
            for it in tree.findall("./channel/item")[:2]:
                self.assertTrue(valid_card(page_for(self.site,BASE,CITADEL,it.findtext("link")).read_text(),it.findtext("title")))
            self.assertFalse(run_one(self.site,BASE,CITADEL)["changed"])
    def test_valid_rss_and_promotion(self):
        rss=f'<rss xmlns:c="http://purl.org/rss/1.0/modules/content/"><channel><item><title>A</title><link>{URL}</link><pubDate>Tue, 22 Dec 2026 00:00:00 GMT</pubDate><c:encoded><![CDATA[<p>{PAR*5}</p>]]></c:encoded></item></channel></rss>'
        rec=parse_citadel(rss)[0];self.assertEqual(rec["kind"],"full")
        tree=load_base(self.site,BASE,CITADEL)
        apply_records(self.site,BASE,CITADEL,tree,[dict(rec,kind="source-link",body="")])
        before=tree.find("./channel/item/guid").text
        self.assertTrue(apply_records(self.site,BASE,CITADEL,tree,[rec]))
        self.assertEqual(before,tree.find("./channel/item/guid").text)
        self.assertFalse(apply_records(self.site,BASE,CITADEL,tree,[dict(rec,kind="source-link",body="")]))
        with self.assertRaises(ValueError):parse_citadel(rss.replace("citadelsecurities.com","example.org"))
    def test_missing_reader_page_fails_closed(self):
        page_for(self.site,BASE,CITADEL,BASE+'/item/'+CITADEL+'/prior/').unlink()
        with self.assertRaises(RuntimeError):load_base(self.site,BASE,CITADEL)
    def test_archive_traversal(self):
        p=self.site/"archive.tar"
        with tarfile.open(p,"w") as tf:
            i=tarfile.TarInfo("../bad");i.size=1;tf.addfile(i,io.BytesIO(b"x"))
        with self.assertRaises(ValueError):restore_tar(p,self.site,True)
    def test_unrelated_files_guard(self):
        (self.site/"index.html").write_text("production index")
        before=inventory(self.site,[CITADEL])
        (self.site/(CITADEL+".xml")).write_text("targeted change")
        assert_same(before,inventory(self.site,[CITADEL]))
        (self.site/(BARCLAYS+".xml")).write_text("unrelated change")
        with self.assertRaises(RuntimeError):assert_same(before,inventory(self.site,[CITADEL]))
        with self.assertRaises(RuntimeError):decide("push",True,"42","",{})
    def test_scoped_deploy_cannot_replace_daily_full_refresh(self):
        deploy={"name":"Deploy to GitHub Pages","conclusion":"success","completed_at":"2026-12-27T00:01:00Z"}
        sources={"name":"Build WebToRSS feeds (per-feed fallback to live copy)","conclusion":"skipped"}
        day,full=deployment([{"steps":[deploy,sources]}])
        self.assertIsNotNone(day);self.assertFalse(full)
        self.assertEqual(decide("schedule",full,"42","1",{})[0],"full")
        self.assertTrue(deployment([{"steps":[deploy,dict(sources,conclusion="success")]}])[1])
        self.assertEqual(deployment([{"steps":[dict(deploy,conclusion="skipped"),sources]}]),(None,False))
    def test_gate(self):
        good={"schema":1,"run_id":"42","sources":{f:{"state":"verified_unchanged"} for f in FEEDS}}
        self.assertEqual(decide("schedule",True,"42","1",good),("skip",[]))
        good["sources"][CITADEL]["state"]="degraded"
        self.assertEqual(decide("schedule",True,"42","1",good),("retry",[CITADEL]))
        self.assertEqual(decide("schedule",True,"43","1",good),("retry",list(FEEDS)))
        self.assertEqual(decide("schedule",False,"42","1",good)[0],"full")
        self.assertEqual(decide("schedule",True,"42","",good)[0],"full")
if __name__=="__main__":unittest.main()

