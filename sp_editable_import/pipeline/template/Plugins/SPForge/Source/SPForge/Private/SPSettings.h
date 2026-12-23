#pragma once
#include "CoreMinimal.h"
#include "Misc/PackageName.h"
#include "Dom/JsonObject.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
// Display shortcuts retain Blender's labels; FKey uses One..Zero for the number row.
inline FString SPPhysical(FString Key){
    int32 P;if(Key.FindLastChar('+',P))Key=Key.Mid(P+1);
    static const TCHAR* Digits[]={TEXT("Zero"),TEXT("One"),TEXT("Two"),TEXT("Three"),TEXT("Four"),TEXT("Five"),TEXT("Six"),TEXT("Seven"),TEXT("Eight"),TEXT("Nine")};
    if(Key.Len()==1 && Key[0]>='0' && Key[0]<='9')return Digits[Key[0]-'0'];
    return Key;
}
inline bool SPHasMod(const FString& Key,const TCHAR* Mod){return Key.StartsWith(FString(Mod)+TEXT("+"));}
struct FSPControl {
    int32 Route=0;
    // Controls own one input edge, button and save field. Each binding has
    // its own mesh, parameter names, ordered image list and texture caches.
    TArray<int32> Members;
    TArray<TArray<int32>> Choices;
    TArray<FString> ChoiceNames;
    // For an input to be active, every ancestor must select this branch.
    TArray<TPair<FName,int32>> Parents;
    FName Caption;
    bool Outfit() const {return !Choices.IsEmpty();}
    bool Indexed() const {return Outfit() || Palette();}
    int32 Count() const {return Outfit()?Choices.Num():Images.Num();}
    FString Identity;
    TArray<FString> Images, Parameters, BackParameters;
    FString BackImage;
    FName Cached, BackCached, Loaded, Pick;
    bool SplitBase() const {return !BackImage.IsEmpty();}
    bool Palette() const {return Images.Num()>1;}
    FString Badge(int32 Index)const{return FString::Printf(TEXT("%d/%d"),Index+1,Count());}
    FString Key, Title, FirstSlot;
    TArray<int32> Slots;
    FName Button, Request, Status, Held, Hidden, SaveField;
};
struct FSPMorphBone {
    FName Bone, Parent;
    FVector ComponentDelta = FVector::ZeroVector;
};
struct FSPMorphTest {
    FName State;
    int32 Choice = INDEX_NONE;
};
struct FSPMorph {
    FString Name, SourceObject, SourceKey, Label, Mode, Group, GroupMode;
    int32 Route = INDEX_NONE, ControlGroup = INDEX_NONE, Order = 0, Count = 1, VertexCount = 0, DeltaCount = 0;
    float Default = 0.f, Speed = 0.75f;
    bool Playing = false, Invert = false, ConditionInvert = false;
    FName ValueState, SpeedState, PlayingState, DirectionState, EvalState;
    TArray<FSPMorphBone> Bones;
    TArray<FSPMorphTest> ConditionTests, FollowTests;
};
struct FSPMorphControl {
    FString Key, Label, Mode;
    TArray<int32> Members;
    FName ValueState, SpeedState, PlayingState, DirectionState;
    FName SliderWidget, PlayButton, LabelWidget, Status, ValueSave, SpeedSave, PlayingSave;
    FName Track() const { return FName(*(SliderWidget.ToString() + TEXT("_Track"))); }
    FName Holding() const { return FName(*(SliderWidget.ToString() + TEXT("_Holding"))); }
    FName Sample() const { return FName(*(SliderWidget.ToString() + TEXT("_Sample"))); }
    float Default = 0.f, Speed = 0.75f;
    bool Playing = false;
};
inline FName SPMask(int Slot){return FName(*FString::Printf(TEXT("bSPSectionHidden_%d"),Slot));}
inline FName SPPeer(int Route){return FName(*FString::Printf(TEXT("SPIncomingMesh_%d"),Route));}
struct FSPRoute {
    FString HostClass, SharedControlsFrom;
    int32 SharedControlsRoute=INDEX_NONE;
    bool HasSharedControls() const {return !SharedControlsFrom.IsEmpty() || SharedControlsRoute!=INDEX_NONE;}
    TArray<FString> Peers,SlotNames,Materials;
    TArray<TPair<int32,int32>> Mirrors;
    // Extra sections which mirror the native visibility of another section.
    // Key is target material slot; Value is source native material slot.
    TMap<int32,int32> VisibilityFollowers;
    // A slot is hidden if any test fails. INDEX_NONE is a plain boolean toggle.
    TMap<int32,TArray<TPair<FName,int32>>> Visibility;
    // Control state variables referenced by local morph FOLLOW / condition tests.
    // Value is true for int outfit selectors (SPOutfit_*) and false for bool toggles (bSPHidden_*).
    TMap<FName,bool> MorphControlStates;
    FString ReferenceSlotName;
    int32 LODs=0,Original=0,Native=0,ReferenceSlotIndex=INDEX_NONE,First=INDEX_NONE;
};
struct FSPCollider {
    FName Driver;
    FVector RestCenter;
    float Radius=0.f;
};
struct FSPChain {
    TArray<FSPCollider> Spheres;
    float ContactRadius=0.f;
    FName Parent;
    TArray<FName> Bones;
    TArray<float> Lengths;
    float Damping,Stiffness,Gravity,Angle,Radius,Wind,Alpha;
    float Decay=0.f;
    float SolverDamping() const {
        return 1.f-FMath::Pow(10.f,-Decay);
    }
};

struct FSPSettings {
    TArray<FString> Followers;
    bool bFollowEntry=false;
    TArray<FSPChain> Dynamics;
    TArray<FSPRoute> Routes;
    int32 Local=INDEX_NONE;
    bool ReuseWidget=false;
    const FSPControl& FirstBinding(const FSPRoute& R)const{return Bindings[R.First];}
    const FSPControl& LocalFirst()const{return FirstBinding(Routes[Local]);}
    FString Mesh, Post, PanelKey, Character, Host, Widget;
    FString Background;
    float ImageOpacity=0.84f;
    static constexpr int32 PerPage=10;
    int32 Pages() const {return FMath::DivideAndRoundUp(Controls.Num(), PerPage);}
    FName PageKey(bool Next,int32 Page) const {
        return FName(*FString::Printf(TEXT("SP%sPage_%d"),Next?TEXT("Next"):TEXT("Prev"),Page));
    }
    TArray<FString> Peers,SlotNames;
    bool ReuseHost=false;
    TArray<FSPControl> Controls, Bindings;
    TArray<FSPMorph> Morphs;
    TArray<FSPMorphControl> MorphControls;
    TArray<TPair<int32,int32>> Mirrors;
    int32 LODs=0;
    bool HasControls() const {return !Controls.IsEmpty();}
    bool HasMorphs() const {return !MorphControls.IsEmpty();}
    bool HasPanel() const {return HasControls() || HasMorphs();}
    bool HasDynamics() const {return !Dynamics.IsEmpty();}
    bool HasVisibilityFollowers() const {
        return Routes.ContainsByPredicate([](const FSPRoute& R){return !R.VisibilityFollowers.IsEmpty();});
    }
    bool HasOutfits() const {return Controls.ContainsByPredicate([](const auto& C){return C.Outfit();});}
    bool HasColors() const {return Controls.ContainsByPredicate([](const auto& C){return C.Palette();});}
    FString Options() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/BP_SPOptions");}
    FString Helper() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/WBP_SPDisk");}
    FString SaveSlot() const {return FString::Printf(TEXT("SPForge_v2_%08X%08X"),FCrc::StrCrc32(*(FPackageName::GetLongPackagePath(Widget)+TEXT("/ABP_CloakHost"))),FCrc::StrCrc32(*Widget));}
    bool Load(){
        auto Fail=[](const TCHAR* Reason){
            UE_LOG(LogTemp,Error,TEXT("SP_SETTINGS Load failed: %s"),Reason);
            return false;
        };
        Controls.Reset();Bindings.Reset();Morphs.Reset();MorphControls.Reset(); FString Raw; TSharedPtr<FJsonObject> Doc;
        if(!FFileHelper::LoadFileToString(Raw,*(FPaths::ProjectDir()/TEXT("plan.json"))) ||
           !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Raw),Doc)||!Doc.IsValid())
            return Fail(TEXT("unable to read or parse plan.json"));
        Mesh=Doc->GetStringField(TEXT("package")); Post=Doc->GetStringField(TEXT("post"));
        PanelKey=Doc->GetStringField(TEXT("panel_key")); Character=Doc->GetStringField(TEXT("character"));
        Host=Doc->GetStringField(TEXT("namespace"))+TEXT("/ABP_CloakHost");
        FString Base=Doc->GetStringField(TEXT("namespace"));
        if(Doc->HasField(TEXT("widget_namespace")))Base=Doc->GetStringField(TEXT("widget_namespace"));
        Widget=Base+TEXT("/WBP_Cloak");
        Background.Reset();
        FString Image;
        if(Doc->TryGetStringField(TEXT("panel_image"),Image)){
            if(!Image.StartsWith(Base+TEXT("/T_SPPanel_"))||!FPackageName::IsValidLongPackageName(Image))
                return Fail(TEXT("invalid panel_image package path"));
            Background=Image+TEXT(".")+FPackageName::GetShortName(Image);
            ImageOpacity=FMath::Clamp(static_cast<float>(Doc->GetNumberField(TEXT("panel_opacity"))),0.f,1.f);
        }
        ReuseHost=false;Doc->TryGetBoolField(TEXT("reuse_host"),ReuseHost);
        ReuseWidget=false;Doc->TryGetBoolField(TEXT("reuse_widget"),ReuseWidget);
        Followers.Reset();Doc->TryGetStringArrayField(TEXT("follow_packages"),Followers);
        bFollowEntry=false;Doc->TryGetBoolField(TEXT("follow_entry"),bFollowEntry);
        if(bFollowEntry && Followers.IsEmpty()){
            Followers.Add(Doc->GetStringField(TEXT("namespace"))+TEXT("/ABP_SPFollowEntry"));
        }
        for(const FString& Path:Followers){
            if(!Path.StartsWith(TEXT("/Game/"))||!FPackageName::IsValidLongPackageName(Path))
                return Fail(TEXT("invalid follower package path"));
        }
        Dynamics.Reset();
        const TArray<TSharedPtr<FJsonValue>>* Chains=nullptr;
        if(Doc->TryGetArrayField(TEXT("physics_chains"),Chains)){
            TSet<FName> Added;
            for(const auto& Value:*Chains){
                const auto& Data=Value->AsObject();
                if(!Data->GetBoolField(TEXT("enabled")) || Data->GetNumberField(TEXT("alpha"))<=0.)continue;
                FSPChain& Chain=Dynamics.AddDefaulted_GetRef();
                Chain.Parent=FName(*Data->GetStringField(TEXT("parent")));
                for(const auto& Bone:Data->GetArrayField(TEXT("bones"))){
                    FName Name(*Bone->AsString());
                    if(Name.IsNone() || Added.Contains(Name))return false;
                    Added.Add(Name);Chain.Bones.Add(Name);
                }
                for(const auto& Length:Data->GetArrayField(TEXT("lengths_cm"))){
                    float L=static_cast<float>(Length->AsNumber());
                    if(!(L>0.f) || !FMath::IsFinite(L))return false;
                    Chain.Lengths.Add(L);
                }
                if(Chain.Bones.IsEmpty() || Chain.Bones.Num()!=Chain.Lengths.Num() || Chain.Parent.IsNone())return false;
                Chain.Damping=Data->GetNumberField(TEXT("damping"));
                Chain.Decay=Data->HasField(TEXT("damping_exponent")) ?
                    static_cast<float>(Data->GetNumberField(TEXT("damping_exponent"))) : 0.5f+3.2f*Chain.Damping;
                if(!FMath::IsFinite(Chain.Decay) || Chain.Decay<.5f || Chain.Decay>7.f)return false;
                Chain.Stiffness=Data->GetNumberField(TEXT("stiffness"));
                Chain.Gravity=Data->GetNumberField(TEXT("gravity"));
                Chain.Angle=Data->GetNumberField(TEXT("angle"));
                Chain.Radius=Data->GetNumberField(TEXT("radius"));
                Chain.Wind=Data->GetNumberField(TEXT("wind"));
                Chain.Alpha=Data->GetNumberField(TEXT("alpha"));
                const TArray<TSharedPtr<FJsonValue>>* Contacts=nullptr;
                if(Data->TryGetArrayField(TEXT("spheres"),Contacts)){
                    if(Contacts->Num()>8)return false;
                    Chain.ContactRadius=Data->GetNumberField(TEXT("contact_cm"));
                    if(!FMath::IsFinite(Chain.ContactRadius)||Chain.ContactRadius<0.f)return false;
                    for(const auto& Item:*Contacts){
                        const auto& Sphere=Item->AsObject();
                        auto& S=Chain.Spheres.AddDefaulted_GetRef();
                        S.Driver=FName(*Sphere->GetStringField(TEXT("bone")));
                        const auto& P=Sphere->GetArrayField(TEXT("center_cm"));
                        if(P.Num()!=3 || S.Driver.IsNone())return false;
                        S.RestCenter=FVector(P[0]->AsNumber(),P[1]->AsNumber(),P[2]->AsNumber());
                        S.Radius=Sphere->GetNumberField(TEXT("radius_cm"));
                        if(S.RestCenter.ContainsNaN()||!FMath::IsFinite(S.Radius)||S.Radius<=0.f)return false;
                    }
                }
            }
        }
        Routes.Reset();Local=INDEX_NONE;
        if(!Doc->HasField(TEXT("routes")) && !Doc->HasField(TEXT("slots")) && Doc->GetArrayField(TEXT("controls")).IsEmpty()){
            Widget=Base+TEXT("/WBP_SPMotion");
            return !Dynamics.IsEmpty() && Host.StartsWith(TEXT("/Game/SPForge/"));
        }
        TArray<TSharedPtr<FJsonObject>> Specs;
        if(Doc->HasField(TEXT("routes"))){
            for(const auto& Item:Doc->GetArrayField(TEXT("routes")))Specs.Add(Item->AsObject());
        }else Specs.Add(Doc);
        for(const auto& Spec:Specs){
            FSPRoute R;
            if(Spec==Doc){
                Spec->TryGetStringArrayField(TEXT("peer_meshes"),R.Peers);
                if(R.Peers.IsEmpty())R.Peers.Add(Mesh);
                R.LODs=Spec->GetArrayField(TEXT("screens")).Num();
            }else{
                if(!Spec->TryGetStringArrayField(TEXT("peers"),R.Peers))return false;
                R.LODs=Spec->GetIntegerField(TEXT("lods"));
            }
            FString Space;
            if(!Spec->TryGetStringField(TEXT("namespace"),Space)||!Space.StartsWith(TEXT("/Game/SPForge/")))return false;
            R.HostClass=Space+TEXT("/ABP_CloakHost.ABP_CloakHost_C");
            if(Spec->HasField(TEXT("shared_controls_from"))){
                const TSharedPtr<FJsonValue> SharedVal=Spec->TryGetField(TEXT("shared_controls_from"));
                if(SharedVal.IsValid() && SharedVal->Type==EJson::String){
                    R.SharedControlsFrom=SharedVal->AsString();
                }else if(SharedVal.IsValid() && SharedVal->Type==EJson::Number){
                    const double Num=SharedVal->AsNumber();
                    if(!FMath::IsFinite(Num)||Num<0.||Num>MAX_int32||FMath::FloorToDouble(Num)!=Num)return false;
                    R.SharedControlsRoute=static_cast<int32>(Num);
                }else if(SharedVal.IsValid() && SharedVal->Type!=EJson::Null){
                    return false;
                }
            }
            bool Passive=false;
            if(Spec->TryGetBoolField(TEXT("passive_palette"),Passive) && Passive)R.HostClass.Reset();
            if(R.Peers.IsEmpty()||R.Peers.Num()>16||R.LODs<1||R.LODs>12)return false;
            if(R.Peers.Contains(Mesh)){if(Local!=INDEX_NONE)return false;Local=Routes.Num();}
            R.Original=Spec->GetIntegerField(TEXT("original_slots"));
            R.Native=Spec->HasField(TEXT("native_slots"))?Spec->GetIntegerField(TEXT("native_slots")):
                (Doc->HasField(TEXT("native_slots"))?Doc->GetIntegerField(TEXT("native_slots")):R.Original);
            if(R.Native<1 || R.Native>R.Original)return false;
            for(const auto& Slot:Spec->GetArrayField(TEXT("slots"))){
                const auto& SlotData=Slot->AsObject();
                const int32 Index=R.SlotNames.Num();
                R.SlotNames.Add(SlotData->GetStringField(TEXT("slot")));
                R.Materials.Add(SlotData->GetStringField(TEXT("material")));
                bool bPlaceholder=false;SlotData->TryGetBoolField(TEXT("placeholder"),bPlaceholder);
                if(Index<R.Native && !bPlaceholder && R.ReferenceSlotIndex==INDEX_NONE){
                    R.ReferenceSlotIndex=Index;R.ReferenceSlotName=R.SlotNames[Index];
                }
            }
            if(R.Original<1 || R.Original>R.SlotNames.Num())return false;
            if(R.ReferenceSlotIndex==INDEX_NONE){R.ReferenceSlotIndex=0;R.ReferenceSlotName=R.SlotNames[0];}
            const TArray<TSharedPtr<FJsonValue>>* SyncList=nullptr;
            if(Spec->HasField(TEXT("visibility_sync"))){
                if(!Spec->TryGetArrayField(TEXT("visibility_sync"),SyncList))return false;
                for(const auto& Item:*SyncList){
                    if(!Item.IsValid()||Item->Type!=EJson::Object)return false;
                    const auto& Entry=Item->AsObject();
                    double TargetVal=-1.,SourceVal=-1.;
                    if(!Entry->TryGetNumberField(TEXT("slot"),TargetVal)||
                       !Entry->TryGetNumberField(TEXT("source"),SourceVal)||
                       !FMath::IsFinite(TargetVal)||!FMath::IsFinite(SourceVal)||
                       FMath::FloorToDouble(TargetVal)!=TargetVal||FMath::FloorToDouble(SourceVal)!=SourceVal)return false;
                    const int32 TargetIdx=static_cast<int32>(TargetVal);
                    const int32 SourceIdx=static_cast<int32>(SourceVal);
                    if(TargetIdx<R.Native||TargetIdx>=R.SlotNames.Num()||SourceIdx<0||SourceIdx>=R.Native||
                       TargetIdx==SourceIdx||R.VisibilityFollowers.Contains(TargetIdx))return false;
                    R.VisibilityFollowers.Add(TargetIdx,SourceIdx);
                }
            }
            for(int32 I=R.Original;I<R.SlotNames.Num();++I){
                if(R.VisibilityFollowers.Contains(I))continue;
                int32 Src=R.Materials.Find(R.Materials[I]);if(Src<0||Src>=R.Original)return false;
                R.Mirrors.Emplace(I,Src);
            }
            Routes.Add(MoveTemp(R));
        }
        for(int32 J=0;J<Routes.Num();++J){
            if(Routes[J].SharedControlsRoute!=INDEX_NONE &&
               (!Routes.IsValidIndex(Routes[J].SharedControlsRoute) || Routes[J].SharedControlsRoute==J))return false;
        }
        if(Local==INDEX_NONE)return Fail(TEXT("local route not found"));
        if(Routes[Local].HostClass.IsEmpty())return Fail(TEXT("local route has empty HostClass"));
        const auto& Here=Routes[Local];Peers=Here.Peers;SlotNames=Here.SlotNames;Mirrors=Here.Mirrors;LODs=Here.LODs;
        for(bool Color:{false,true})for(int32 J=0;J<Specs.Num();++J)for(const auto& Item:Specs[J]->GetArrayField(TEXT("controls"))){
            const auto& Row=Item->AsObject();FSPControl C;C.Route=J;
            auto& R=Routes[J];const int32 Original=R.Original;
            C.Key=Row->GetStringField(TEXT("key"));C.Title=Row->GetStringField(TEXT("label"));
            FString Kind;Row->TryGetStringField(TEXT("kind"),Kind);
                if(R.HostClass.IsEmpty() && Kind!=TEXT("texture"))return false;
            if((Kind==TEXT("texture"))!=Color)continue;
            if(Color){
                if(!Row->TryGetStringArrayField(TEXT("images"),C.Images) || !C.Palette() ||
                   !Row->TryGetStringArrayField(TEXT("parameters"),C.Parameters) || C.Parameters.IsEmpty())return false;
                for(const auto& P:C.Images)if(!P.StartsWith(TEXT("/Game/"))||!FPackageName::IsValidLongPackageName(P))return false;
                if(Row->HasField(TEXT("back_original")) || Row->HasField(TEXT("back_parameters"))){
                    if(!Row->TryGetStringField(TEXT("back_original"),C.BackImage) ||
                       !C.BackImage.StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(C.BackImage) ||
                       !Row->TryGetStringArrayField(TEXT("back_parameters"),C.BackParameters) ||
                       !C.BackParameters.Contains(TEXT("BaseMap_Backface")) || C.BackParameters.Contains(TEXT("BaseMap")))return false;
                    for(const auto& P:C.BackParameters)if(!C.Parameters.Contains(P))return false;
                }
            }else if(HasColors())return false;
            for(const auto& S:Row->GetArrayField(TEXT("slots"))){
                int32 Index=(int32)S->AsNumber();if(!R.Materials.IsValidIndex(Index))return false;
                if(C.Palette()){
                    if(Index>=Original||R.Materials[Index]!=Row->GetStringField(TEXT("material")))return false;
                }else if(Index<Original)return false;
                if(C.Slots.Contains(Index))return false;
                C.Slots.Add(Index);
            }
            if(C.Slots.IsEmpty())return false;
            if(Kind==TEXT("outfit")){
                TSet<int32> Used;
                const auto& Options=Row->GetArrayField(TEXT("choices"));
                for(const auto& Value:Options){
                    const auto& Option=Value->AsObject();
                    C.ChoiceNames.Add(Option->GetStringField(TEXT("label")));
                    auto& Slots=C.Choices.AddDefaulted_GetRef();
                    for(const auto& S:Option->GetArrayField(TEXT("slots"))){
                        int32 Slot=S->AsNumber();
                        if(!C.Slots.Contains(Slot)||Used.Contains(Slot))return false;
                        Used.Add(Slot);Slots.Add(Slot);
                    }
                    // The last choice may hide every section controlled by this switch.
                    if(Slots.IsEmpty() && C.Choices.Num()!=Options.Num())return false;
                }
                if(Used.Num()!=C.Slots.Num()||C.Count()<2)return false;
            }else if(!Color&&!Kind.IsEmpty()&&Kind!=TEXT("toggle"))return false;
            if(C.Key.IsEmpty() || C.Key==PanelKey)return false;
            const int32 Existing=Controls.IndexOfByPredicate([&](const auto& Other){return C.Key==Other.Key;});
            const bool bMatchesSharedSource=Existing!=INDEX_NONE && (
                (!R.SharedControlsFrom.IsEmpty() && Routes[Controls[Existing].Route].Peers.Contains(R.SharedControlsFrom)) ||
                (R.SharedControlsRoute!=INDEX_NONE && Controls[Existing].Route==R.SharedControlsRoute));
            const bool bSharedMirror=bMatchesSharedSource
                && (Controls[Existing].Palette()==Color)
                && (Controls[Existing].Outfit()==C.Outfit())
                && (Controls[Existing].Count()==C.Count());
            if(Existing!=INDEX_NONE && !bSharedMirror && (!Color || Controls[Existing].Route!=J || !Controls[Existing].Palette() ||
                    Controls[Existing].Images.Num()!=C.Images.Num()))return false;
            if(R.First==INDEX_NONE)R.First=Bindings.Num();
            C.FirstSlot=R.SlotNames[C.Slots[0]];
            const FString Id=FString::FromInt(Existing==INDEX_NONE?Controls.Num():Existing);
            C.Button=FName(*(TEXT("PartButton_")+Id)); C.Request=FName(*(TEXT("bPartRequest_")+Id));
            C.Status=FName(*(TEXT("PartStatus_")+Id)); C.Held=FName(*(TEXT("bPartHeld_")+Id));
            C.Hidden=FName(*(TEXT("bSPHidden_")+Id));
            if(Color){
                const FString CacheId=FString::FromInt(Bindings.Num());
                C.Hidden=FName(*(TEXT("SPChoice_")+Id));C.Cached=FName(*(TEXT("SPTexture_")+CacheId));
                if(C.SplitBase())C.BackCached=FName(*(TEXT("SPBackTexture_")+CacheId));
                C.Loaded=FName(*(TEXT("SPLoaded_")+Id));C.Pick=FName(*(TEXT("SPPick_")+Id));
                C.Identity=(J>0?R.Peers[0]+TEXT("|"):FString())+Row->GetStringField(TEXT("material"))+TEXT("|")+FString::Join(C.Images,TEXT("|"))+(C.SplitBase()?TEXT("|")+C.BackImage:FString());
            }else if(C.Outfit()){
                C.Hidden=FName(*(TEXT("SPOutfit_")+Id));C.Caption=FName(*(TEXT("Title_")+Id));
                if(bSharedMirror){
                    C.SaveField=Controls[Existing].SaveField;
                }else{
                    const FString Identity=R.Peers[0]+TEXT("|")+C.Key+TEXT("|")+C.Title+TEXT("|")+FString::Join(C.ChoiceNames,TEXT("|"));
                    C.SaveField=FName(*FString::Printf(TEXT("Outfit_%08X"),FCrc::StrCrc32(*Identity)));
                }
            }else{
                if(bSharedMirror){
                    C.SaveField=Controls[Existing].SaveField;
                }else{
                    int Duplicate=0;for(const auto& Other:Controls)if(Other.Title==C.Title)++Duplicate;
                    C.SaveField=FName(*FString::Printf(TEXT("Toggle_%08X_%d"),FCrc::StrCrc32(*C.Title),Duplicate));
                }
            }
            const int32 Group=Existing==INDEX_NONE?Controls.Add(C):Existing;
            Controls[Group].Members.Add(Bindings.Add(MoveTemp(C)));
        }
        // Keep the single-instance identity unchanged. Reordering a list or
        // changing a group's membership starts that group on its originals.
        for(auto& C:Controls)if(C.Palette()){
            TArray<FString> Parts;
            for(int32 I:C.Members)if(!Routes[Bindings[I].Route].HasSharedControls())Parts.Add(Bindings[I].Identity);
            if(Parts.IsEmpty())for(int32 I:C.Members)Parts.Add(Bindings[I].Identity);
            Parts.Sort();
            const FString Identity=FString::Join(Parts,TEXT("||"));
            C.SaveField=FName(*FString::Printf(TEXT("Palette_%08X"),FCrc::StrCrc32(*Identity)));
            for(int32 I:C.Members)Bindings[I].SaveField=C.SaveField;
        }
        // Compile the hierarchy once. The widget and animation host must make
        // the same decision and issue at most one visibility write per slot/LOD.
        for(auto& C:Controls)if(!C.Palette()){
            auto& R=Routes[C.Route];
            for(const auto& Parent:Controls){
                if(&Parent==&C || Parent.Route!=C.Route || !Parent.Outfit())continue;
                const bool Overlaps=C.Slots.ContainsByPredicate([&](int Slot){return Parent.Slots.Contains(Slot);});
                if(!Overlaps)continue;
                if(C.Outfit() && Parent.Slots.Num()<C.Slots.Num())continue;
                // A group containing only a nested selector can cover exactly
                // the same slots as its child. The compiler emits parents first.
                if(C.Outfit() && Parent.Slots.Num()==C.Slots.Num() && (&Parent > &C))continue;
                const int32 Option=Parent.Choices.IndexOfByPredicate([&](const auto& Group){
                    return !C.Slots.ContainsByPredicate([&](int Slot){return !Group.Contains(Slot);});
                });
                if(Option==INDEX_NONE)return false;
                C.Parents.Emplace(Parent.Hidden,Option);
            }
            for(int Slot:C.Slots){
                auto& Tests=R.Visibility.FindOrAdd(Slot);
                const int32 Option=C.Choices.IndexOfByPredicate([&](const auto& Group){return Group.Contains(Slot);});
                if(!C.Outfit() && Tests.ContainsByPredicate([](const auto& Item){return Item.Value==INDEX_NONE;}))return false;
                Tests.Emplace(C.Hidden,Option);
            }
            for(int32 BIdx:C.Members){
                const auto& B=Bindings[BIdx];
                if(B.Route==C.Route)continue;
                auto& BR=Routes[B.Route];
                for(int Slot:B.Slots){
                    auto& Tests=BR.Visibility.FindOrAdd(Slot);
                    const int32 Option=B.Choices.IndexOfByPredicate([&](const auto& Group){return Group.Contains(Slot);});
                    if(!B.Outfit() && Tests.ContainsByPredicate([](const auto& Item){return Item.Value==INDEX_NONE;}))return false;
                    Tests.Emplace(C.Hidden,Option);
                }
            }
        }
        for(const auto& R:Routes){
            if(HasControls() && R.First==INDEX_NONE)return Fail(TEXT("route missing first binding"));
            for(const auto& Pair:R.Mirrors)if(!R.Visibility.Contains(Pair.Key))return Fail(TEXT("mirror target lacks visibility rule"));
            for(const auto& Pair:R.VisibilityFollowers)if(R.Visibility.Contains(Pair.Key))return Fail(TEXT("visibility follower overlaps controlled slot"));
            if(R.Visibility.Num()!=R.Mirrors.Num())return Fail(TEXT("route visibility rule count mismatch"));
        }
        {
            auto ParseTests=[&](const TSharedPtr<FJsonObject>& Row,const TCHAR* Key,FSPRoute& Route,TArray<FSPMorphTest>& Out){
                if(!Row->HasField(Key))return true;
                const TArray<TSharedPtr<FJsonValue>>* List=nullptr;
                if(!Row->TryGetArrayField(Key,List))return Fail(TEXT("morph predicate tests must be an array"));
                for(const auto& Item:*List){
                    if(!Item.IsValid()||Item->Type!=EJson::Object)return Fail(TEXT("morph predicate test must be an object"));
                    const auto& Obj=Item->AsObject();
                    FString ControlKey;
                    if(!Obj->TryGetStringField(TEXT("control_key"),ControlKey)||ControlKey.IsEmpty())
                        return Fail(TEXT("morph predicate missing control_key"));
                    const FSPControl* Ctrl=Controls.FindByPredicate([&](const FSPControl& C){
                        return !C.Palette() && C.Key.Equals(ControlKey,ESearchCase::IgnoreCase);
                    });
                    if(!Ctrl){
                        UE_LOG(LogTemp,Error,TEXT("SP_SETTINGS morph predicate unknown control_key=%s"),*ControlKey);
                        return false;
                    }
                    double ChoiceVal=-1.;
                    if(Obj->HasField(TEXT("choice")) && (!Obj->TryGetNumberField(TEXT("choice"),ChoiceVal)||
                       !FMath::IsFinite(ChoiceVal)||FMath::FloorToDouble(ChoiceVal)!=ChoiceVal))
                        return Fail(TEXT("morph predicate invalid choice"));
                    const int32 Choice=static_cast<int32>(ChoiceVal);
                    if(Ctrl->Outfit()){
                        if(Choice<0||Choice>=Ctrl->Count())return Fail(TEXT("morph outfit predicate choice out of range"));
                        Route.MorphControlStates.Add(Ctrl->Hidden,true);
                        Out.Add({Ctrl->Hidden,Choice});
                    }else{
                        if(Choice!=INDEX_NONE)return Fail(TEXT("morph toggle predicate requires choice == -1"));
                        Route.MorphControlStates.Add(Ctrl->Hidden,false);
                        Out.Add({Ctrl->Hidden,INDEX_NONE});
                    }
                }
                return true;
            };
            for(int32 J=0;J<Specs.Num();++J){
                const TSharedPtr<FJsonObject>& MorphSource=(J==Local && Doc->HasField(TEXT("morphs")))?Doc:Specs[J];
                const TArray<TSharedPtr<FJsonValue>>* MorphRows=nullptr;
                if(!MorphSource->TryGetArrayField(TEXT("morphs"),MorphRows)||MorphRows->IsEmpty())continue;
                TSet<FString> RouteNames;
                for(int32 I=0;I<MorphRows->Num();++I){
                    const auto& Value=(*MorphRows)[I];
                    if(!Value.IsValid()||Value->Type!=EJson::Object)return Fail(TEXT("morph entry must be an object"));
                    const auto& Row=Value->AsObject();
                    FSPMorph& M=Morphs.AddDefaulted_GetRef();
                    M.Route=J;M.Name=Row->GetStringField(TEXT("name"));
                    M.SourceObject=Row->GetStringField(TEXT("source_object"));
                    M.SourceKey=Row->GetStringField(TEXT("source_key"));
                    M.Label=Row->GetStringField(TEXT("label"));
                    M.Mode=Row->GetStringField(TEXT("mode"));
                    Row->TryGetStringField(TEXT("group"),M.Group);
                    Row->TryGetStringField(TEXT("group_mode"),M.GroupMode);
                    if(M.Name.IsEmpty()||M.SourceObject.IsEmpty()||M.SourceKey.IsEmpty()||M.Label.IsEmpty()||RouteNames.Contains(M.Name))
                        return Fail(TEXT("invalid or duplicate morph metadata"));
                    RouteNames.Add(M.Name);
                    const double DefaultValue=Row->GetNumberField(TEXT("default")),SpeedValue=Row->GetNumberField(TEXT("speed"));
                    if(!FMath::IsFinite(DefaultValue)||DefaultValue<0.||DefaultValue>1.||
                       !FMath::IsFinite(SpeedValue)||SpeedValue<.1||SpeedValue>2.)
                        return Fail(TEXT("morph default or speed out of range"));
                    M.Default=static_cast<float>(DefaultValue);M.Speed=static_cast<float>(SpeedValue);
                    if(!Row->TryGetBoolField(TEXT("playing"),M.Playing)||!Row->TryGetBoolField(TEXT("invert"),M.Invert))
                        return Fail(TEXT("morph missing playing or invert flag"));
                    M.ConditionInvert=false;Row->TryGetBoolField(TEXT("condition_invert"),M.ConditionInvert);
                    M.VertexCount=Row->GetIntegerField(TEXT("vertex_count"));
                    M.DeltaCount=Row->GetIntegerField(TEXT("delta_count"));
                    if(M.VertexCount<=0||M.DeltaCount<=0)return Fail(TEXT("morph vertex/delta count must be positive"));
                    double OrderValue=0.,CountValue=1.;
                    if(!Row->TryGetNumberField(TEXT("order"),OrderValue)||!Row->TryGetNumberField(TEXT("count"),CountValue)||
                       !FMath::IsFinite(OrderValue)||!FMath::IsFinite(CountValue)||OrderValue<0.||CountValue<1.||
                       FMath::FloorToDouble(OrderValue)!=OrderValue||FMath::FloorToDouble(CountValue)!=CountValue)
                        return Fail(TEXT("morph order or count invalid"));
                    M.Order=static_cast<int32>(OrderValue);M.Count=static_cast<int32>(CountValue);
                    if(M.Mode!=TEXT("MANUAL")&&M.Mode!=TEXT("ANIMATED")&&M.Mode!=TEXT("FOLLOW"))
                        return Fail(TEXT("unsupported morph mode"));
                    if(M.Group.IsEmpty())M.GroupMode.Reset();
                    else if(M.GroupMode!=TEXT("SYNC")&&(M.GroupMode!=TEXT("SEQUENCE")||M.Order>=M.Count))
                        return Fail(TEXT("invalid morph group_mode or order"));
                    if(!ParseTests(Row,TEXT("condition_tests"),Routes[J],M.ConditionTests)||
                       !ParseTests(Row,TEXT("follow_tests"),Routes[J],M.FollowTests))
                        return false;
                    if(M.Mode==TEXT("FOLLOW") && M.FollowTests.IsEmpty())
                        return Fail(TEXT("FOLLOW morph requires non-empty follow_tests"));
                    M.ValueState=FName(*FString::Printf(TEXT("SPMorphValue_%d"),I));
                    M.SpeedState=FName(*FString::Printf(TEXT("SPMorphSpeed_%d"),I));
                    M.PlayingState=FName(*FString::Printf(TEXT("SPMorphPlaying_%d"),I));
                    M.DirectionState=FName(*FString::Printf(TEXT("SPMorphDirection_%d"),I));
                    M.EvalState=FName(*FString::Printf(TEXT("SPMorphEval_%d"),I));
                    const TArray<TSharedPtr<FJsonValue>>* MorphBones=nullptr;
                    if(Row->TryGetArrayField(TEXT("bones"),MorphBones)){
                        for(const auto& Item:*MorphBones){
                            if(!Item.IsValid()||Item->Type!=EJson::Object)return Fail(TEXT("morph bone entry must be an object"));
                            const auto& Obj=Item->AsObject();
                            auto& B=M.Bones.AddDefaulted_GetRef();
                            B.Bone=FName(*Obj->GetStringField(TEXT("bone")));
                            B.Parent=FName(*Obj->GetStringField(TEXT("parent")));
                            const TArray<TSharedPtr<FJsonValue>>* DeltaArr=nullptr;
                            if(B.Bone.IsNone()||B.Parent.IsNone()||!Obj->TryGetArrayField(TEXT("component_delta"),DeltaArr)||DeltaArr->Num()!=3)
                                return Fail(TEXT("morph bone missing bone, parent, or component_delta"));
                            B.ComponentDelta=FVector((*DeltaArr)[0]->AsNumber(),(*DeltaArr)[1]->AsNumber(),(*DeltaArr)[2]->AsNumber());
                            if(B.ComponentDelta.ContainsNaN())return Fail(TEXT("morph bone component_delta contains NaN"));
                        }
                    }
                    if(M.Bones.IsEmpty())return Fail(TEXT("morph entry missing bone-driven SP_MB_* bones"));
                }
            }
            TMap<FString,int32> Groups;
            for(int32 I=0;I<Morphs.Num();++I){
                auto& M=Morphs[I];const FString Key=M.Group.IsEmpty()?M.Name:M.Group;
                int32* Found=Groups.Find(Key);
                if(Found){
                    auto& Group=MorphControls[*Found];
                    if(Group.Mode!=M.Mode)return Fail(TEXT("morph group has conflicting modes"));
                    M.ControlGroup=*Found;Group.Members.Add(I);
                }else{
                    M.ControlGroup=MorphControls.Num();Groups.Add(Key,M.ControlGroup);
                    auto& Group=MorphControls.AddDefaulted_GetRef();
                    Group.Key=Key;Group.Label=M.Label;Group.Mode=M.Mode;Group.Default=M.Default;
                    Group.Speed=M.Speed;Group.Playing=M.Playing;Group.Members.Add(I);
                    const uint32 Id=FCrc::StrCrc32(*Key);
                    Group.ValueState=FName(*FString::Printf(TEXT("SPMorphValue_%08X"),Id));
                    Group.SpeedState=FName(*FString::Printf(TEXT("SPMorphSpeed_%08X"),Id));
                    Group.PlayingState=FName(*FString::Printf(TEXT("SPMorphPlaying_%08X"),Id));
                    Group.DirectionState=FName(*FString::Printf(TEXT("SPMorphDirection_%08X"),Id));
                    Group.SliderWidget=FName(*FString::Printf(TEXT("SPMorphSlider_%d"),M.ControlGroup));
                    Group.PlayButton=FName(*FString::Printf(TEXT("SPMorphPlay_%d"),M.ControlGroup));
                    Group.LabelWidget=FName(*FString::Printf(TEXT("SPMorphLabel_%d"),M.ControlGroup));
                    Group.Status=FName(*FString::Printf(TEXT("SPMorphStatus_%d"),M.ControlGroup));
                    Group.ValueSave=FName(*FString::Printf(TEXT("MorphValue_%08X"),Id));
                    Group.SpeedSave=FName(*FString::Printf(TEXT("MorphSpeed_%08X"),Id));
                    Group.PlayingSave=FName(*FString::Printf(TEXT("MorphPlaying_%08X"),Id));
                }
            }
        }
        if(!HasPanel() && (HasVisibilityFollowers() || HasDynamics())){
            Widget=Base+TEXT("/WBP_SPMotion");
        }
        if(!(LODs>=1 && LODs<=12 && (HasPanel() || HasVisibilityFollowers() || HasDynamics()) && Host.StartsWith(TEXT("/Game/SPForge/"))))
            return Fail(TEXT("final settings validation failed"));
        return true;
    }
};
inline FSPSettings& SPSettings(){static FSPSettings S;return S;}
