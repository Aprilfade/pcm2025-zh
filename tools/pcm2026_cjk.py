import hashlib, json, struct

from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

BASE=ROOT/"build/assets/PCM/Content"

OUT=ROOT/"build/payload"

def sha(blob):return hashlib.sha256(blob).hexdigest()



def align(n,a):return (n+a-1)//a*a



# Verified patch plan per original (unpatched) game DLL, keyed by SHA256.
#
# The two earlier builds could be described by a single RVA delta per region,
# but build 26869579 was recompiled: the instructions around the patch sites
# differ (r12->r15, rbx->r14, a short jne became a near jne), so each site now
# carries its real RVA and the bytes that must already be there. Position is
# still cross-checked by the assertion in patch(); adding a build without
# locating all five sites in its disassembly will fail loudly.
#
#   load_rcx / guard_cmp / guard_body : emitted into the injected .cjkext block
#   map_ret / map_store / fallback    : continuations inside the unicode helper
#   guard_cont / advance_a / advance_b: continuations inside the font helpers
BUILDS={
 # Steam build 26323369 (also the target of 25827667 / 25503277 / earlier)
 'f6d0de8ef2d13e731143e020571dd191107b485c7f58a62f7e77ffc9813f09d0':dict(
  build='26323369',
  load_rcx='498B8D38020000',              # mov rcx,[r13+0x238]
  guard_cmp='4181FC00010000',             # cmp r12d,0x100
  guard_body='410FB6CC488D41544803C0890CC3',
  map_ret=0x6c95e7, map_store=0x6c9611, fallback=0x6c94c0,
  guard_cont=0x6827aa, advance_a=0x682bff, advance_b=0x682beb,
  sites=[(0x6c926e,'0F851D010000','jmp',0x6c929a),
         (0x6c94ba,'81FA13200000','jmp','map'),
         (0x682489,'7569','bytes','7269'),
         (0x68279c,'410FB6CC488D41544803C0890CC3','jmp','guard'),
         (0x682bf7,'81FA000100007DEC','jmp','advance')]),
 # Steam build 26869579
 'da0188c3eaeb6d7321b80de380fd2bf518ee185dbf0eef1840eb1efbe0a5370f':dict(
  build='26869579',
  load_rcx='498B8F38020000',              # mov rcx,[r15+0x238]
  guard_cmp='4181FF00010000',             # cmp r15d,0x100
  guard_body='410FB6CF488D41544803C041890CC6',
  map_ret=0x7510ae, map_store=0x7510d8, fallback=0x750f7c,
  guard_cont=0x709fb9, advance_a=0x70a42f, advance_b=0x70a41b,
  sites=[(0x750d31,'0F8514010000','jmp',0x750d5d),
         (0x750f76,'81FA13200000','jmp','map'),
         (0x709b67,'0F858F000000','bytes','0F828F000000'),
         (0x709faa,'410FB6CF488D41544803C041890CC6','jmp','guard'),
         (0x70a427,'81FA000100007DEC','jmp','advance')]),
}


def build_dll(mapping,diagnostic=False):
    data=bytearray((OUT/'GameCyclingDLL_Master.original.dll').read_bytes())
    assert sha(data) in BUILDS,'Unsupported game DLL'
    plan=BUILDS[sha(data)]
    pe=struct.unpack_from('<I',data,60)[0];opt=pe+24
    count=struct.unpack_from('<H',data,pe+6)[0];st=opt+struct.unpack_from('<H',data,pe+20)[0]
    sa,fa=struct.unpack_from('<II',data,opt+32)
    sections=[struct.unpack_from('<IIII',data,st+i*40+8) for i in range(count)]
    def off(rva):return next(ro+rva-va for vs,va,rs,ro in sections if va<=rva<va+rs)
    assert st+(count+1)*40<=min(s[3] for s in sections if s[3])
    base=align(max(va+max(vs,rs) for vs,va,rs,ro in sections),sa);raw=align(len(data),fa)
    code=bytearray();labels={};fix=[]
    def emit(s):code.extend(bytes.fromhex(s))
    def label(s):labels[s]=base+len(code)
    def jump(op,target):emit(op);fix.append((len(code),target));code.extend(b'\0'*4)
    label('map');emit('81FAFFFF0000');jump('0F87','fallback')
    emit('488D05');fix.append((len(code),'table'));code.extend(b'\0'*4)
    emit('8B0490 85C0');jump('0F84','fallback')
    if diagnostic:
        emit('498B8730020000 8B805C150000 4489C9 83E103 83F103 C1E102 D3E8 83E00F 83F80A')
        jump('0F82','digit');emit('83C007');label('digit');emit('83C030 89C2');jump('E9',plan['map_ret'])
    else:
        emit(plan['load_rcx']);jump('E9',plan['map_store'])
    label('fallback');emit('81FA13200000');jump('E9',plan['fallback'])
    label('guard');emit(plan['guard_cmp']);jump('0F83',plan['guard_cont'])
    emit(plan['guard_body']);jump('E9',plan['guard_cont'])
    label('advance');emit('81FA00010000');jump('0F82',plan['advance_a'])
    emit('3B915C150000');jump('0F83',plan['advance_b'])
    emit('488B8140150000 4863D2 488B04D0 F30F104020 4883C438 C3')
    endcode=len(code);code.extend(b'\0'*(align(len(code),16)-len(code)));label('table')
    table=bytearray(65536*4)
    for ch,index in mapping.items():struct.pack_into('<I',table,ord(ch)*4,index)
    code.extend(table)
    for pos,target in fix:struct.pack_into('<i',code,pos,(labels[target] if isinstance(target,str) else target)-(base+pos+4))
    patches=[]
    def patch(rva,old,kind,arg):
        before=bytes.fromhex(old);where=off(rva)
        assert data[where:where+len(before)]==before,(hex(rva),data[where:where+len(before)].hex(),old)
        new=(b'\xe9'+struct.pack('<i',(labels[arg] if isinstance(arg,str) else arg)-rva-5)
             if kind=='jmp' else bytes.fromhex(arg))
        assert len(new)<=len(before)
        after=new+b'\x90'*(len(before)-len(new));data[where:where+len(before)]=after
        patches.append(dict(rva=hex(rva),before=old,after=after.hex()))
    for site in plan['sites']:patch(*site)
    for rva,before_hex,after_hex in plan.get('constants',()):
        before=bytes.fromhex(before_hex);after=bytes.fromhex(after_hex)
        assert len(after)==len(before),(hex(rva),'constant length mismatch')
        where=off(rva)
        assert data[where:where+len(before)]==before,(hex(rva),data[where:where+len(before)].hex(),before_hex)
        data[where:where+len(before)]=after
        patches.append(dict(rva=hex(rva),before=before_hex,after=after_hex,kind='constant'))
    hdr=bytearray(40);hdr[:8]=b'.cjkext\0'
    struct.pack_into('<IIII',hdr,8,len(code),base,align(len(code),fa),raw);struct.pack_into('<I',hdr,36,0x60000020)
    data[st+count*40:st+(count+1)*40]=hdr
    struct.pack_into('<H',data,pe+6,count+1);struct.pack_into('<I',data,opt+56,align(base+len(code),sa));struct.pack_into('<I',data,opt+64,0)
    data.extend(b'\0'*(raw-len(data)));data.extend(code);data.extend(b'\0'*(align(len(data),fa)-len(data)))
    import capstone
    md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_64)
    decoded=list(md.disasm(code[:endcode],base));assert sum(i.size for i in decoded)==endcode
    (OUT/'patch-disassembly.txt').write_text('\n'.join(f'{i.address:08x}: {i.mnemonic} {i.op_str}' for i in decoded))
    (OUT/'patches.json').write_text(json.dumps(patches,indent=2))
    return bytes(data)
