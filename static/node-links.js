// The official meshcore.io/map page embeds map.meshcore.io without forwarding
// query parameters. Link directly to that map using the complete public key.
window.appendMeshcoreLink=(container,node)=>{
 if(!node||typeof node.id!=='string'||!/^[0-9a-f]{64}$/i.test(node.id))return;
 const row=document.createElement('p'),link=document.createElement('a');
 link.href='https://map.meshcore.io/?public_key='+node.id.toLowerCase();
 link.target='_blank';link.rel='noopener noreferrer';
 link.textContent='Auf MeshCore-Karte öffnen ↗';
 row.append(link);container.append(row);
};
