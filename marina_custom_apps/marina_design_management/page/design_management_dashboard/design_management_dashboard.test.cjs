// Run from any directory: node --test path/to/design_management_dashboard.test.cjs
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"design_management_dashboard.js"),"utf8");

function fixture(){
    const fields=["year","season","collection","drop","mood_board",
        "assigned_merchandiser","current_milestone","deadline_status"];
    const events=new Map(), elements=new Map(), requests=[], alerts=[], routes=[];
    const wrapper={};
    let nextFailure, builds=0, button;
    function element(){
        return {
            value:"", markup:"", options:[], disabled:false,
            html(markup){this.markup=markup;return this;},
            text(text){this.label=text;return this;},
            empty(){this.options=[];this.markup="";return this;},
            append(item){this.options.push(item.value);return this;},
            val(value){if(value===undefined)return this.value;this.value=value;return this;},
            prop(name,value){this[name]=value;return this;}
        };
    }
    function get(key){
        if(!elements.has(key))elements.set(key,element());
        return elements.get(key);
    }
    function bind(selector,name,handler){
        const key=selector+" "+name;
        assert(!events.has(key),"duplicate handler: "+key);
        events.set(key,handler);
    }
    const selector=field=>'[data-filter="'+field+'"]';
    const main={
        html(){},
        find(query){
            if(query==="[data-filter]")return {
                each(fn){fields.forEach((field,i)=>fn(i,{
                    value:get(selector(field)).value,dataset:{filter:field}
                }));}
            };
            const el=get(query);
            el.on=(name,handler)=>bind(query,name,handler);
            return el;
        },
        on(name,query,handler){bind(query,name,handler);}
    };
    const page={};
    const frappe={
        pages:{"design-management-dashboard":page},
        ui:{make_app_page(){
            builds++;return {main,add_inner_button(_label,handler){button=handler;}};
        }},
        utils:{escape_html:String},
        show_alert(alert){alerts.push(alert);},
        set_route(...parts){routes.push(parts);},
        call({method,args}){
            if(nextFailure){const err=nextFailure;nextFailure=null;throw err;}
            let resolve,reject;
            const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});
            // Frappe's Deferred chain has then/catch but no native finally.
            const wrap=p=>({
                then(yes,no){return wrap(p.then(yes,no));},
                catch(no){return wrap(p.catch(no));}
            });
            requests.push({kind:method.endsWith("_options")?"boards":"stats",
                args:JSON.parse(JSON.stringify(args)),resolve,reject});
            return wrap(promise);
        }
    };
    vm.runInNewContext(source,{frappe,__:(x)=>x,$:(x)=>typeof x==="string"?element():x,
        console:{error(){}}},{filename:"design_management_dashboard.js"});
    return {
        requests,alerts,routes,builds:()=>builds,
        load:()=>page.on_page_load(wrapper), show:()=>page.on_page_show(wrapper),
        refresh:()=>button(), apply:()=>events.get(".mdm-filter-apply click")(),
        hierarchy(field,value){
            get(selector(field)).value=value;
            return events.get(["year","season","collection","drop"].map(selector).join(",")+" change")();
        },
        set:(field,value)=>{get(selector(field)).value=value;},
        board:get(selector("mood_board")), summary:get(".mdm-summary"),
        clickMilestone(){
            events.get(".mdm-milestone-drilldown click").call({attr:key=>
                key==="data-milestone"?"PPS Approval":"active"
            },{preventDefault(){}});
        },
        failNext:()=>{nextFailure=new Error("Synchronous transport error");}
    };
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));
const render=(request,total)=>request.resolve({message:{total, delayed:total, average_completion:45}});
const boardOptions=(request,names)=>request.resolve({message:names});
const hasTotal=(f,n)=>assert.match(f.summary.markup,new RegExp('class="h3 mt-2">'+n+'<'));
const failure=()=>new Error("Request failed");

test("cold page load starts both requests; success fills the dashboard and unlocks Mood Board",async()=>{
    const f=fixture();
    f.load();
    assert.deepEqual(f.requests.map(r=>r.kind),["boards","stats"]);
    assert.equal(f.board.disabled,true);
    assert.match(f.summary.markup,/Loading design statistics/);
    boardOptions(f.requests[0],["Rose","Amber"]);
    render(f.requests[1],148);
    await settle();
    hasTotal(f,148);
    assert.equal(f.board.disabled,false);
    assert.deepEqual(f.board.options,["","Rose","Amber"]);
});

test("rejected or empty first response is retryable without replacing handlers",async()=>{
    const f=fixture();f.load();
    f.requests[0].reject(failure());
    f.requests[1].reject(failure());
    await settle();
    assert.equal(f.board.disabled,false);
    assert.match(f.summary.markup,/Use Refresh to retry/);
    f.refresh();
    f.requests[2].resolve({});
    await settle();
    assert.match(f.summary.markup,/Use Refresh to retry/);
    f.show();
    render(f.requests[3],64);
    await settle();
    hasTotal(f,64);
    assert.equal(f.builds(),1);
});

test("Apply and Refresh work repeatedly; concurrent duplicates are still suppressed",async()=>{
    const f=fixture();f.load();
    boardOptions(f.requests[0],[]);
    render(f.requests[1],148);
    await settle();
    f.set("deadline_status","Delayed");
    f.apply();
    f.refresh();
    f.show();
    assert.equal(f.requests.length,3);
    assert.deepEqual(f.requests[2].args,{deadline_status:"Delayed"});
    render(f.requests[2],64);
    await settle();
    hasTotal(f,64);
    f.refresh();
    f.requests[3].reject(failure());
    await settle();
    hasTotal(f,64);
    assert.match(f.alerts.at(-1).message,/Previous figures are still shown/);
    f.set("deadline_status","On Track");
    f.apply();
    render(f.requests[4],84);
    await settle();
    hasTotal(f,84);
    assert.equal(f.requests.filter(r=>r.kind==="boards").length,1);
});

test("hierarchy arguments, selection retention, and stale success/failure are guarded",async()=>{
    const f=fixture();f.load();
    boardOptions(f.requests[0],["Rose"]);
    render(f.requests[1],148);
    await settle();
    f.board.val("Rose");
    f.hierarchy("year"," 2027 ");
    f.hierarchy("season","Summer");
    f.hierarchy("collection","Summer");
    f.hierarchy("drop","Drop- 01");
    assert.deepEqual(f.requests[5].args,{year:"2027",season:"Summer",collection:"Summer",drop:"Drop- 01"});
    boardOptions(f.requests[2],["Old"]);
    f.requests[3].reject(failure());
    await settle();
    assert.equal(f.board.disabled,true);
    assert.deepEqual(f.board.options,["","Rose"]);
    assert.equal(f.alerts.length,0);
    boardOptions(f.requests[5],["Rose","Amber"]);
    await settle();
    boardOptions(f.requests[4],["Stale after latest"]);
    await settle();
    assert.equal(f.board.disabled,false);
    assert.equal(f.board.val(),"Rose");
    assert.deepEqual(f.board.options,["","Rose","Amber"]);
    f.hierarchy("drop","Drop- 02");
    boardOptions(f.requests[6],["Other"]);
    await settle();
    assert.equal(f.board.val(),"");
    f.hierarchy("drop","Drop- 03");
    f.requests[7].reject(failure());
    await settle();
    assert.equal(f.board.disabled,false);
    assert.match(f.alerts.at(-1).message,/Mood Board/);
});

test("synchronous call failures release both controls and do not abort initial stats",async()=>{
    const f=fixture();
    f.failNext();
    f.load();
    assert.equal(f.board.disabled,false);
    assert.equal(f.requests[0].kind,"stats");
    render(f.requests[0],148);
    await settle();
    f.failNext();
    f.refresh();
    hasTotal(f,148);
    f.refresh();
    render(f.requests[1],2);
    await settle();
    hasTotal(f,2);
});

test("cached page lifecycle survives repeated dashboard-to-grid Back and Forward",async()=>{
    const f=fixture();
    f.show();
    f.show(); // Frappe may show again while the original request is pending.
    assert.equal(f.requests.length,2);
    boardOptions(f.requests[0],["Rose"]);
    render(f.requests[1],148);
    await settle();
    f.set("year","2027");
    f.board.val("Rose");
    f.clickMilestone();
    for(let i=0;i<3;i++){
        f.show(); // Back into the same cached page wrapper.
        assert.equal(f.board.val(),"Rose");
        assert.equal(f.board.disabled,false);
        hasTotal(f,148);
        // Forward shows the existing grid; it does not reinitialize the dashboard.
    }
    assert.equal(f.builds(),1);
    assert.equal(f.routes.length,1);
    const [grid,origin,view,milestone,filters]=f.routes[0];
    assert.deepEqual([grid,origin,view,milestone],["design-followup-grid","dashboard","active","PPS%20Approval"]);
    assert.deepEqual(JSON.parse(decodeURIComponent(filters)),{year:"2027",mood_board:"Rose"});
    f.apply();
    assert.equal(f.requests.length,3);
    render(f.requests[2],12);
    await settle();
    hasTotal(f,12);
});
