// The graph is compiled into normal Engine + UMG blueprint operations. There are
// no runtime plugin classes. Scan results other than matched meshes are local to
// SPDiscover. A menu proxy can have its post process and animation tick disabled.
using PPin=UEdGraphPin*;
using PName=FName;
static const FName ListName(TEXT("SPTargets"));
static const FName ScanName(TEXT("SPDiscover"));
static const FName ApplyName(TEXT("SPApply"));
static const FName DirtyName(TEXT("SPRefresh"));
static const FName DelayName(TEXT("SPAge"));
static const FName BodyCount(TEXT("SPBody"));
static const FName AltCount(TEXT("SPAlt"));
static const FName CopyCount(TEXT("SPCopies"));
static const FName ShownCount(TEXT("SPShown"));
static const FName ChangedCount(TEXT("SPFixed"));

PPin Inc(FPanelGraph& G,PPin In,PName Key,int X,int Y){
    return G.Set(In,Key,X,Y,G.Math(TEXT("Add_IntInt"),G.Get(Key,X-2,Y+1),X-1,Y+1,nullptr,TEXT("1")));
}
// The array is fixed for the duration of this synchronous traversal. Each nested
// traversal uses an independent index. No accumulated references in the event graph.
template<typename F>
void EachPeer(FPanelGraph& G,PPin In,PPin Array,PName Key,int X,int Y,F Body){
    auto* Start=G.Set(In,Key,X,Y,nullptr,TEXT("0"));
    auto* Id=G.Get(Key,X,Y-1);
    auto* Length=G.Array(TEXT("Array_Length"),Array,X,Y-2)->GetReturnValuePin();
    auto* Test=G.Branch(Start,G.Math(TEXT("Less_IntInt"),Id,X+1,Y-1,Length),X+2,Y);
    auto* Seq=G.Sequence(Test->GetThenPin(),X+3,Y);
    auto* Advance=Inc(G,Seq->GetThenPinGivenIndex(1),Key,X+4,Y+2);
    G.Link(Advance,Test->GetExecPin());
    auto* Value=G.At(Array,Id,X+3,Y-1);
    auto* Valid=G.Branch(Seq->GetThenPinGivenIndex(0),G.Valid(Value,X+4,Y-1),X+5,Y);
    Body(Valid->GetThenPin(),Value);
}
PPin AssetPath(FPanelGraph& G,PPin Mesh,int X,int Y){
    auto* A=G.Call(USkeletalMeshComponent::StaticClass(),TEXT("GetSkeletalMeshAsset"),X,Y,Mesh);
    auto* P=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("GetPathName"),X+1,Y);
    G.Link(A->GetReturnValuePin(),P->FindPinChecked(TEXT("Object")));return P->GetReturnValuePin();
}
PPin SameAsset(FPanelGraph& G,PPin Path,const FString& Package,int X,int Y){
    auto* Test=G.Call(UKismetStringLibrary::StaticClass(),TEXT("EqualEqual_StrStr"),X,Y);
    G.Link(Path,Test->FindPinChecked(TEXT("A")));
    G.Default(Test,TEXT("B"),*(Package+TEXT(".")+FPackageName::GetShortName(Package)));
    return Test->GetReturnValuePin();
}
PPin MatchesRoute(FPanelGraph& G,PPin Mesh,const FSPRoute& R,int X,int Y){
    const auto& C=SPSettings().Controls[R.First];
    auto* Slot=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y,Mesh);
    G.Default(Slot,TEXT("MaterialSlotName"),*C.FirstSlot);
    auto* Match=G.Math(TEXT("EqualEqual_IntInt"),Slot->GetReturnValuePin(),X+1,Y,nullptr,*FString::FromInt(C.Slots[0]));
    auto* Vis=G.Call(USceneComponent::StaticClass(),TEXT("IsVisible"),X,Y+1,Mesh);
    auto* Path=AssetPath(G,Mesh,X,Y+2);
    PPin Allowed=nullptr;int I=0;
    for(const auto& P:R.Peers){
        auto* Ok=SameAsset(G,Path,P,X+2,Y+2+I);
        Allowed=Allowed?G.Math(TEXT("BooleanOR"),Allowed,X+3,Y+2+I,Ok):Ok;++I;
    }
    // A runtime duplicate can be renamed. Accept it only with the mod-specific
    // generated slot AND all original / added names at their exact indices.
    const auto& Names=R.SlotNames;
    if(!C.Palette() && Names.Num()<=32){
        auto* Same=G.Math(TEXT("EqualEqual_IntInt"),G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetNumMaterials"),X,Y+6,Mesh)->GetReturnValuePin(),X+1,Y+6,nullptr,*FString::FromInt(Names.Num()));
        for(int J=0;J<Names.Num();++J){
            auto* Look=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y+7+J,Mesh);
            G.Default(Look,TEXT("MaterialSlotName"),*Names[J]);
            auto* Exact=G.Math(TEXT("EqualEqual_IntInt"),Look->GetReturnValuePin(),X+1,Y+7+J,nullptr,*FString::FromInt(J));
            Same=G.Math(TEXT("BooleanAND"),Same,X+2,Y+7+J,Exact);
        }
        Allowed=G.Math(TEXT("BooleanOR"),Allowed,X+3,Y+5,Same);
    }
    return G.Math(TEXT("BooleanAND"),G.Math(TEXT("BooleanAND"),Vis->GetReturnValuePin(),X+2,Y,Match),X+4,Y,Allowed);
}
PPin Eligible(FPanelGraph& G,PPin Mesh,int X,int Y){
    PPin Any=nullptr;
    for(const auto& R:SPSettings().Routes){
        auto* Hit=MatchesRoute(G,Mesh,R,X,Y);
        Any=Any?G.Math(TEXT("BooleanOR"),Any,X+5,Y,Hit):Hit;
        Y+=R.SlotNames.Num()+10;
    }
    return Any;
}
// IsVisible is only a flag. Authorize input on an actually recent mesh with
// a live, non-hidden owner. Background copies may still inherit saved settings.
PPin LiveBranch(FPanelGraph& G,PPin In,PPin Mesh,int X,int Y,PPin* Miss=nullptr){
    auto* Owner=G.Call(UActorComponent::StaticClass(),TEXT("GetOwner"),X,Y+1,Mesh)->GetReturnValuePin();
    auto* Exists=G.Branch(In,G.Valid(Owner,X+1,Y+1),X+2,Y);
    auto* Hidden=G.Read(Owner,AActor::StaticClass(),TEXT("bHidden"),X+2,Y+2);
    auto* Recent=G.Call(UPrimitiveComponent::StaticClass(),TEXT("WasRecentlyRendered"),X+2,Y+1,Mesh);
    G.Default(Recent,TEXT("Tolerance"),TEXT("0.35"));
    auto* Live=G.Branch(Exists->GetThenPin(),G.Math(TEXT("BooleanAND"),Recent->GetReturnValuePin(),X+4,Y+1,G.Math(TEXT("Not_PreBool"),Hidden,X+3,Y+2)),X+5,Y);
    if(Miss){auto* Either=G.Sequence(Exists->GetElsePin(),X+6,Y+2);G.Link(Live->GetElsePin(),Either->GetExecPin());*Miss=Either->GetThenPinGivenIndex(0);}
    return Live->GetThenPin();
}
void Remember(FPanelGraph& G,PPin In,PPin Mesh,int X,int Y){
    // Only run the full layout checks after a fast match against any family.
    PPin Fast=nullptr;int N=0;
    for(const auto& R:SPSettings().Routes){
        auto* Check=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),X,Y+1+N,Mesh);
        const auto& C=SPSettings().Controls[R.First];G.Default(Check,TEXT("MaterialSlotName"),*C.FirstSlot);
        auto* Test=G.Math(TEXT("EqualEqual_IntInt"),Check->GetReturnValuePin(),X+1,Y+1+N,nullptr,*FString::FromInt(C.Slots[0]));
        Fast=Fast?G.Math(TEXT("BooleanOR"),Fast,X+2,Y+1+N,Test):Test;++N;
    }
    auto* Candidate=G.Branch(In,Fast,X+2,Y);
    auto* Ok=G.Branch(Candidate->GetThenPin(),Eligible(G,Mesh,X+3,Y+1),X+8,Y);
    auto* Add=G.Array(TEXT("Array_AddUnique"),G.Get(ListName,X+8,Y-1),X+9,Y);
    G.Link(Mesh,Add->FindPinChecked(TEXT("NewItem")));auto* Done=G.Run(Ok->GetThenPin(),Add);
    auto* First=G.Branch(Done,G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPreferred"),X+9,Y-2),X+10,Y-2,nullptr,TEXT("0")),X+11,Y);
    auto* Active=LiveBranch(G,First->GetThenPin(),Mesh,X+12,Y);
    G.Set(Active,TEXT("SPPreferred"),X+18,Y,Add->GetReturnValuePin());
}
void DiscoverPeers(FPanelGraph& G,PPin In){
    In=G.Set(In,TEXT("SPPreferred"),0,0,nullptr,TEXT("-1"));
    auto* Reset=G.Run(In,G.Array(TEXT("Array_Clear"),G.Get(ListName,0,-1),1,0));
    auto* Seq=G.Sequence(Reset,2,0);Seq->AddInputPin();Seq->AddInputPin();
    G.Run(Seq->GetThenPinGivenIndex(3),G.Array(TEXT("Array_Clear"),G.Get(TEXT("SPComponents"),3,28),4,28));
    auto* Target=G.Get(TargetMesh,2,-3);
    auto* Has=G.Branch(Seq->GetThenPinGivenIndex(0),G.Valid(Target,3,-3),4,-3);
    Remember(G,Has->GetThenPin(),Target,5,-4);
    // Normal path stays scoped to pawn and skeletal actor classes.
    int K=0;
    for(auto* Class:{APawn::StaticClass(),ASkeletalMeshActor::StaticClass()}){
        int Y=6+K*11;
        auto* Find=G.Call(UGameplayStatics::StaticClass(),TEXT("GetAllActorsOfClass"),3,Y);
        GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("ActorClass")),Class);
        auto* Begin=G.Run(Seq->GetThenPinGivenIndex(++K),Find);
        EachPeer(G,Begin,Find->FindPinChecked(TEXT("OutActors")),TEXT("SPActorI"),4,Y,[&](PPin Act,PPin Actor){
            auto* Comps=G.Call(AActor::StaticClass(),TEXT("K2_GetComponentsByClass"),10,Y-1,Actor);
            GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Comps->FindPinChecked(TEXT("ComponentClass")),USkeletalMeshComponent::StaticClass());
            auto* Stored=G.Set(Act,TEXT("SPComponents"),11,Y,Comps->GetReturnValuePin());
            EachPeer(G,Stored,G.Get(TEXT("SPComponents"),11,Y-2),TEXT("SPCompI"),12,Y,[&](PPin Step,PPin Item){
                auto* As=G.AsMesh(Step,Item,18,Y);Remember(G,As->GetValidCastPin(),As->GetCastResultPin(),19,Y);
            });
        });
    }
}
// A new request or loss of the last live known peer can reach
// this fallback. The actor snapshot is owned by the widget until completion or teardown.
// Walk the most recently spawned actors first. Bound the K2 loop to 384 per tick.
void SeekStage(FPanelGraph& G,PPin In){
    auto* Actors=G.Get(TEXT("SPStageActors"),0,-1);
    auto* Work=G.Sequence(In,1,0);Work->AddInputPin();
    auto* Fresh=G.Branch(Work->GetThenPinGivenIndex(0),G.Array(TEXT("Array_IsNotEmpty"),Actors,1,2)->GetReturnValuePin(),2,0);
    auto* Find=G.Call(UGameplayStatics::StaticClass(),TEXT("GetAllActorsOfClass"),3,0);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("ActorClass")),AActor::StaticClass());
    auto* Stored=G.Set(G.Run(Fresh->GetElsePin(),Find),TEXT("SPStageActors"),4,0,Find->FindPinChecked(TEXT("OutActors")));
    G.Set(Stored,TEXT("SPRemaining"),5,0,G.Array(TEXT("Array_Length"),Actors,4,1)->GetReturnValuePin());
    auto* Start=G.Set(Work->GetThenPinGivenIndex(1),TEXT("SPBatch"),2,5,nullptr,TEXT("0"));
    auto* Id=G.Get(TEXT("SPRemaining"),3,6);
    auto* More=G.Math(TEXT("Greater_IntInt"),Id,4,6,nullptr,TEXT("0"));
    auto* Waiting=G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPreferred"),3,7),4,7,nullptr,TEXT("0"));
    auto* Pending=G.Math(TEXT("BooleanAND"),More,5,6,Waiting);
    auto* Budget=G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPBatch"),4,8),5,8,nullptr,TEXT("384"));
    auto* Test=G.Branch(Start,G.Math(TEXT("BooleanAND"),Pending,6,6,Budget),7,5);
    auto* Prev=G.Set(Test->GetThenPin(),TEXT("SPRemaining"),8,5,G.Math(TEXT("Subtract_IntInt"),Id,7,7,nullptr,TEXT("1")));
    auto* Step=G.Sequence(Prev,9,5);
    G.Link(Inc(G,Step->GetThenPinGivenIndex(1),TEXT("SPBatch"),10,9),Test->GetExecPin());
    auto* Actor=G.At(Actors,Id,9,6);
    auto* Valid=G.Branch(Step->GetThenPinGivenIndex(0),G.Valid(Actor,10,6),11,5);
    // Actor render time can be stale for scene captures. Gate on the matched component.
    auto* Comps=G.Call(AActor::StaticClass(),TEXT("K2_GetComponentsByClass"),14,6,Actor);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Comps->FindPinChecked(TEXT("ComponentClass")),USkeletalMeshComponent::StaticClass());
    auto* Parts=G.Set(Valid->GetThenPin(),TEXT("SPComponents"),15,5,Comps->GetReturnValuePin());
    EachPeer(G,Parts,G.Get(TEXT("SPComponents"),15,7),TEXT("SPCompI"),16,5,[&](PPin Exec,PPin Item){
        auto* As=G.AsMesh(Exec,Item,22,5);Remember(G,As->GetValidCastPin(),As->GetCastResultPin(),23,5);
    });
    auto* End=G.Run(Work->GetThenPinGivenIndex(2),G.Array(TEXT("Array_Clear"),G.Get(TEXT("SPComponents"),2,12),3,11));
    auto* Finished=G.Branch(End,Pending,5,11);
    G.Run(Finished->GetElsePin(),G.Array(TEXT("Array_Clear"),Actors,6,12));
}
void ApplyPeers(FPanelGraph& G,PPin In){
    int X=1;for(auto Key:{BodyCount,AltCount,ShownCount,ChangedCount,CopyCount})In=G.Set(In,Key,X++,0,nullptr,TEXT("0"));
    In=G.Set(In,TEXT("SPLevels"),5,-1,nullptr,TEXT(""));
    auto* All=G.Sequence(In,6,0);
    EachPeer(G,All->GetThenPinGivenIndex(0),G.Get(ListName,6,-1),TEXT("SPPeerI"),7,0,[&](PPin InPeer,PPin Mesh){
        auto* Dispatch=G.Sequence(InPeer,12,0);int RI=0;
        for(const auto& R:SPSettings().Routes){
        if(RI>=2)Dispatch->AddInputPin();const int J=RI++;
        auto* Ok=G.Branch(Dispatch->GetThenPinGivenIndex(J),MatchesRoute(G,Mesh,R,13,-6),18,0);
        auto* Apply=G.Sequence(Ok->GetThenPin(),19,0);int Index=0;
        auto Next=[&](){if(Index>=2)Apply->AddInputPin();return Apply->GetThenPinGivenIndex(Index++);};
        auto* Base=G.Branch(Next(),SameAsset(G,AssetPath(G,Mesh,20,-4),R.Peers[0],22,-4),23,-4);
        Inc(G,Base->GetThenPin(),BodyCount,25,-5);
        PPin Alt=nullptr;
        for(int I=1;I<R.Peers.Num();++I){
            auto* Here=SameAsset(G,AssetPath(G,Mesh,17,-13-I),R.Peers[I],19,-13-I);
            Alt=Alt?G.Math(TEXT("BooleanOR"),Alt,20,-13-I,Here):Here;
        }
        if(Alt){auto* Kind=G.Branch(Base->GetElsePin(),Alt,24,-3);Inc(G,Kind->GetThenPin(),AltCount,25,-3);Inc(G,Kind->GetElsePin(),CopyCount,25,-2);}
        else Inc(G,Base->GetElsePin(),CopyCount,25,-3);
        // One short entry per matched component. Predicted LOD can differ from a view's actual draw.
        auto* Limit=G.Branch(Next(),G.Math(TEXT("Less_IntInt"),G.Get(TEXT("SPPeerI"),20,-10),21,-10,nullptr,TEXT("8")),22,-9);
        auto* Tag=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),22,-8);
        G.Default(Tag,TEXT("A"),TEXT("   B"));
        if(Alt){auto* S=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),21,-7);
            G.Default(S,TEXT("A"),TEXT("   S"));G.Default(S,TEXT("B"),TEXT("   C"));G.Link(Alt,S->FindPinChecked(TEXT("bPickA")));G.Link(S->GetReturnValuePin(),Tag->FindPinChecked(TEXT("B")));}
        else G.Default(Tag,TEXT("B"),TEXT("   C"));
        G.Link(SameAsset(G,AssetPath(G,Mesh,18,-8),R.Peers[0],21,-8),Tag->FindPinChecked(TEXT("bPickA")));
        auto* Level=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("GetPredictedLODLevel"),22,-11,Mesh);
        auto* Number=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Conv_IntToString"),23,-11);
        G.Link(Level->GetReturnValuePin(),Number->FindPinChecked(TEXT("InInt")));
        auto* Recent=G.Call(UPrimitiveComponent::StaticClass(),TEXT("WasRecentlyRendered"),23,-12,Mesh);
        G.Default(Recent,TEXT("Tolerance"),TEXT("0.35"));
        auto* Star=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),24,-12);
        G.Default(Star,TEXT("A"),TEXT("*"));G.Default(Star,TEXT("B"),TEXT(""));G.Link(Recent->GetReturnValuePin(),Star->FindPinChecked(TEXT("bPickA")));
        PPin Tags=G.Get(TEXT("SPLevels"),23,-10);int DX=24;
        for(auto* Add:{Tag,Number,Star}){
            auto* Join=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),DX++,-10);
            G.Link(Tags,Join->FindPinChecked(TEXT("A")));G.Link(Add->GetReturnValuePin(),Join->FindPinChecked(TEXT("B")));Tags=Join->GetReturnValuePin();
        }
        G.Set(Limit->GetThenPin(),TEXT("SPLevels"),27,-9,Tags);
        // Apply color to the original slots first. Extra parts inherit their
        // own component's material via the established mirror logic below.
        for(const auto& C:SPSettings().Controls)if(C.Route==J && C.Palette())for(int Slot:C.Slots){
            const int Y=Index*6;Palette::Apply(G,Next(),Mesh,C,Slot,Y);
        }
        for(auto Pair:R.Mirrors){
            int Y=Index*4;
            auto Read=[&](int Id,int DX){auto* M=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterial"),DX,Y+1,Mesh);
                G.Default(M,TEXT("ElementIndex"),*FString::FromInt(Id));return M->GetReturnValuePin();};
            auto* Local=Read(Pair.Value,20);auto* Copy=Read(Pair.Key,21);
            auto* Diff=G.Math(TEXT("NotEqual_ObjectObject"),Local,22,Y+1,Copy);
            auto* Needs=G.Branch(Next(),G.Math(TEXT("BooleanAND"),Diff,23,Y+1,G.Valid(Local,22,Y+2)),24,Y);
            auto* Set=G.Call(UPrimitiveComponent::StaticClass(),TEXT("SetMaterial"),25,Y,Mesh);
            G.Default(Set,TEXT("ElementIndex"),*FString::FromInt(Pair.Key));G.Link(Local,Set->FindPinChecked(TEXT("Material")));G.Run(Needs->GetThenPin(),Set);
        }
        for(const auto& C:SPSettings().Controls)if(C.Route==J && !C.Palette())for(int Slot:C.Slots)for(int L=0;L<R.LODs;++L){
            int Y=Index*4;
            auto* Read=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),20,Y,Mesh);
            G.Default(Read,TEXT("MaterialID"),*FString::FromInt(Slot));G.Default(Read,TEXT("LODIndex"),*FString::FromInt(L));
            auto* Hidden=G.Get(C.Hidden,21,Y+1);
            auto* Needs=G.Branch(G.Run(Next(),Read),G.Math(TEXT("EqualEqual_BoolBool"),Read->GetReturnValuePin(),22,Y+1,Hidden),23,Y);
            auto* Write=G.Call(USkinnedMeshComponent::StaticClass(),TEXT("ShowMaterialSection"),25,Y,Mesh);
            for(auto Name:{TEXT("MaterialID"),TEXT("SectionIndex")})G.Default(Write,Name,*FString::FromInt(Slot));
            G.Default(Write,TEXT("LODIndex"),*FString::FromInt(L));G.Link(G.Math(TEXT("Not_PreBool"),Hidden,24,Y+1),Write->FindPinChecked(TEXT("bShow")));
            auto* Done=G.Run(Needs->GetThenPin(),Write);Inc(G,Done,ChangedCount,27,Y);
        }
        int Y=Index*4;auto* Read=ReadCloakVisibility(SPSettings().Controls[R.First],G,Mesh,20,Y);
        auto* Shown=G.Branch(G.Run(Next(),Read),Read->GetReturnValuePin(),22,Y);Inc(G,Shown->GetThenPin(),ShownCount,24,Y);
        }
    });
    // Report component counts and the first control's actual LOD0 state, not a promise about screen pixels.
    PPin Line=nullptr;int Col=8;
    auto Field=[&](const TCHAR* Caption,FName Key){
        auto* Conv=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Conv_IntToString"),Col,-12);
        G.Link(G.Get(Key,Col,-13),Conv->FindPinChecked(TEXT("InInt")));
        auto* Join=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
        G.Default(Join,TEXT("A"),Caption);G.Link(Conv->GetReturnValuePin(),Join->FindPinChecked(TEXT("B")));
        if(!Line)Line=Join->GetReturnValuePin();else{
            auto* Concat=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+2,-11);
            G.Link(Line,Concat->FindPinChecked(TEXT("A")));G.Link(Join->GetReturnValuePin(),Concat->FindPinChecked(TEXT("B")));Line=Concat->GetReturnValuePin();
        }Col+=3;
    };
    Field(TEXT("BODY  "),BodyCount);Field(TEXT("     ALT  "),AltCount);Field(TEXT("     COPY  "),CopyCount);Field(TEXT("     ON  "),ShownCount);Field(TEXT("     FIX  "),ChangedCount);
    auto* Prefix=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col,-12);
    G.Link(Line,Prefix->FindPinChecked(TEXT("A")));G.Default(Prefix,TEXT("B"),TEXT("\nLOD"));
    auto* Suffix=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
    G.Link(Prefix->GetReturnValuePin(),Suffix->FindPinChecked(TEXT("A")));G.Link(G.Get(TEXT("SPLevels"),Col,-13),Suffix->FindPinChecked(TEXT("B")));
    Line=Suffix->GetReturnValuePin();Col+=2;
    auto* Footer=G.Call(UKismetStringLibrary::StaticClass(),TEXT("Concat_StrStr"),Col+1,-12);
    G.Link(Line,Footer->FindPinChecked(TEXT("A")));
    auto* SaveInfo=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),Col,-13);
    G.Default(SaveInfo,TEXT("A"),TEXT("   SAVE FAILED"));G.Default(SaveInfo,TEXT("B"),TEXT("   SAVE"));
    G.Link(G.Get(TEXT("bSPWriteError"),Col-1,-13),SaveInfo->FindPinChecked(TEXT("bPickA")));
    G.Link(SaveInfo->GetReturnValuePin(),Footer->FindPinChecked(TEXT("B")));
    Line=Footer->GetReturnValuePin();Col+=2;
    auto* Different=G.Call(UKismetStringLibrary::StaticClass(),TEXT("NotEqual_StrStr"),Col,-10);
    G.Link(Line,Different->FindPinChecked(TEXT("A")));G.Link(G.Get(TEXT("SPLine"),Col,-9),Different->FindPinChecked(TEXT("B")));
    auto* Either=G.Branch(All->GetThenPinGivenIndex(1),Different->GetReturnValuePin(),Col+1,-10);
    auto* Cache=G.Set(Either->GetThenPin(),TEXT("SPLine"),Col+2,-10,Line);
    auto* Convert=G.Call(UKismetTextLibrary::StaticClass(),TEXT("Conv_StringToText"),Col+3,-9);
    G.Link(G.Get(TEXT("SPLine"),Col+2,-9),Convert->FindPinChecked(TEXT("InString")));
    auto* Print=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),Col+4,-10,G.Get(TEXT("SPMetrics"),Col+3,-11));
    G.Link(Convert->GetReturnValuePin(),Print->FindPinChecked(TEXT("InText")));G.Run(Cache,Print);
}

void UpdatePeers(FPanelGraph& G,PPin In,PPin Border){
    auto* Open=G.Call(UWidget::StaticClass(),TEXT("IsVisible"),12,55,Border)->GetReturnValuePin();
    auto* Refresh=G.Get(DirtyName,12,56);
    auto* Wanted=G.Math(TEXT("BooleanOR"),Open,13,55,Refresh);
    if(SPSettings().HasColors()){
        // Check late previews periodically while a color override is active.
        PPin Color=nullptr;
        for(const auto& C:SPSettings().Controls)if(C.Palette()){
            auto* Used=G.Math(TEXT("Greater_IntInt"),G.Get(C.Hidden,8,60),9,60,nullptr,TEXT("0"));
            Color=Color?G.Math(TEXT("BooleanOR"),Color,10,61,Used):Used;
        }
        auto* Seq=G.Sequence(In,9,58);
        auto* Wait=G.Branch(Seq->GetThenPinGivenIndex(0),G.Math(TEXT("BooleanAND"),Color,10,58,G.Math(TEXT("Not_PreBool"),Wanted,9,59)),11,58);
        Inc(G,Wait->GetThenPin(),DelayName,12,58);
        auto* DueNow=G.Math(TEXT("GreaterEqual_IntInt"),G.Get(DelayName,11,59),12,59,nullptr,TEXT("45"));
        Wanted=G.Math(TEXT("BooleanOR"),Wanted,14,59,G.Math(TEXT("BooleanAND"),Color,13,59,DueNow));
        In=Seq->GetThenPinGivenIndex(1);
    }
    auto* Active=G.Branch(In,Wanted,14,54);
    auto* Work=G.Sequence(Active->GetThenPin(),15,54);Work->AddInputPin();
    auto* Due=G.Math(TEXT("GreaterEqual_IntInt"),G.Get(DelayName,15,55),16,55,nullptr,TEXT("45"));
    auto* Scan=G.Branch(Work->GetThenPinGivenIndex(0),G.Math(TEXT("BooleanOR"),Refresh,17,55,Due),18,54);
    auto* Found=G.Invoke(Scan->GetThenPin(),ScanName,19,53);
    G.Set(Found,DelayName,20,53,nullptr,TEXT("0"));Inc(G,Scan->GetElsePin(),DelayName,20,55);
    auto* Done=G.Invoke(Work->GetThenPinGivenIndex(1),ApplyName,18,58);
    G.Set(Done,DirtyName,19,58,nullptr,TEXT("false"));
    auto* Release=G.Branch(Work->GetThenPinGivenIndex(2),Open,20,59);
    auto* Targets=G.Get(ListName,20,61);
    auto* Drop=G.Branch(Active->GetElsePin(),G.Array(TEXT("Array_IsNotEmpty"),Targets,17,61)->GetReturnValuePin(),18,60);
    auto* Clear=G.Array(TEXT("Array_Clear"),Targets,21,60);
    G.Run(Drop->GetThenPin(),Clear);G.Link(Release->GetElsePin(),Clear->GetExecPin());
}
void InstallPeers(UWidgetBlueprint* BP){
    AddVariable(BP,DirtyName);AddVariable(BP,TEXT("bSPPendingOpen"));
    FEdGraphPinType Type;Type.PinCategory=UEdGraphSchema_K2::PC_Int;
    for(FName Name:TArray<FName>{DelayName,BodyCount,AltCount,CopyCount,ShownCount,ChangedCount,TEXT("SPPreferred"),TEXT("SPRemaining"),TEXT("SPBatch"),TEXT("SPActorI"),TEXT("SPCompI"),TEXT("SPPeerI")})
        FBlueprintEditorUtils::AddMemberVariable(BP,Name,Type);
    Type.PinCategory=UEdGraphSchema_K2::PC_String;FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPLine"),Type);
    FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPLevels"),Type);
    Type.PinCategory=UEdGraphSchema_K2::PC_Object;Type.ContainerType=EPinContainerType::Array;
    Type.PinSubCategoryObject=UActorComponent::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPComponents"),Type);
    Type.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,ListName,Type);
    Type.PinSubCategoryObject=AActor::StaticClass();FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPStageActors"),Type);
    for(auto Fn:{ScanName,ApplyName,FName(TEXT("SPSeek"))}){
        auto* Graph=FBlueprintEditorUtils::CreateNewGraph(BP,Fn,UEdGraph::StaticClass(),UEdGraphSchema_K2::StaticClass());
        FBlueprintEditorUtils::AddFunctionGraph(BP,Graph,true,static_cast<UFunction*>(nullptr));
        TArray<UK2Node_FunctionEntry*> Entries;Graph->GetNodesOfClass(Entries);check(Entries.Num()==1);
        FPanelGraph G(Graph);auto* Start=Entries[0]->FindPinChecked(UEdGraphSchema_K2::PN_Then);
        if(Fn==ScanName)DiscoverPeers(G,Start);else if(Fn==ApplyName)ApplyPeers(G,Start);else SeekStage(G,Start);
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}
