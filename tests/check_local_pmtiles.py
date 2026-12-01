"""Prove the selected PMTiles browser build can read an archive without HTTP."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.environ.get("MARINECAST_BROWSER_PATH"))
    page = browser.new_page()
    assert page.add_script_tag(path=str(Path(os.environ["MARINECAST_PMTILES_BUNDLE"])))
    result = page.evaluate("""
    async () => {
      // PMTiles v3 with one synthetic z0 vector tile, one directory entry, and empty metadata.
      const tile = Uint8Array.of(26,11,10,4,116,101,115,116,40,128,32,120,2);
      const directory = Uint8Array.of(1,0,1,tile.length,1);
      const metadata = new TextEncoder().encode('{}');
      const header = new Uint8Array(127);
      header.set(new TextEncoder().encode('PMTiles'));
      header[7]=3;
      const view = new DataView(header.buffer);
      const tileOffset=127+directory.length+metadata.length;
      for(const [offset,value] of [[8,127],[16,directory.length],[24,127+directory.length],
        [32,metadata.length],[40,tileOffset],[56,tileOffset],[64,tile.length],[72,1],[80,1],[88,1]]){
        view.setBigUint64(offset,BigInt(value),true);
      }
      header.set([1,1,1,1],96); // clustered, uncompressed index and tiles, MVT
      const file = new File([header,directory,metadata,tile],'synthetic-region.pmtiles');
      let requests=0;
      window.fetch=()=>{requests++;throw new Error('Unexpected HTTP fetch');};
      const archive = new pmtiles.PMTiles(new pmtiles.FileSource(file));
      const data = await archive.getZxy(0,0,0);
      return {requests,tileMatches:!!data&&new Uint8Array(data.data).every((n,i)=>n===tile[i])
        &&data.data.byteLength===tile.length};
    }
    """)
    assert result == {"requests": 0, "tileMatches": True}, result
    print("PASS: synthetic PMTiles archive decoded through FileSource with zero HTTP calls")
    browser.close()
